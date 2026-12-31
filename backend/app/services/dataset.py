"""Datasets - the questions an agent is tested on, as versioned cases.

This module owns storage, access and versioning. Every change to a dataset's
cases goes through :meth:`DatasetService._mint`, which writes the next version
under a lock on the dataset row; nothing else writes a version, so "every change
mints a version" is a property of one method rather than of every caller.

Case text is copied from conversations and from files people upload, and it is
then exported and handed to models. A credential in it is redacted before the
case is stored, on every way in.
"""

import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import takewhile
from typing import Any, Literal
from uuid import UUID

from pydantic import JsonValue, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.agents.isolation import capability_tools
from app.agents.spec import AgentSpec
from app.agents.system_agents import CASE_GENERATOR, IMPROVER, JUDGE
from app.core.audit import record_audit
from app.core.blocking import run_blocking
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    EvalSuiteInUseError,
    NotFoundError,
)
from app.core.exceptions import ValidationError as InvalidCaseError
from app.core.field_errors import field_problems, refused_field
from app.core.permissions import Perm, Scope
from app.core.redaction import redact_secrets
from app.db.locks import LockScope, hold_subject
from app.db.models.case_generation import CaseOrigin
from app.db.models.conversation import Conversation, Message
from app.db.models.dataset import CaseSource, Dataset, DatasetCase, DatasetChange, DatasetVersion
from app.db.updates import writable
from app.repositories import (
    agent_repo,
    agent_run_repo,
    case_generation_repo,
    case_key_draft_repo,
    conversation_member_repo,
    conversation_repo,
    credential_repo,
    dataset_repo,
    message_rating_repo,
    organization_repo,
    personal_data_repo,
    promotion_gate_repo,
    resource_grant_repo,
    room_repo,
    run_outcome_repo,
    user_repo,
)
from app.schemas.dataset import (
    MAX_HISTORY_TURNS,
    AnswerAs,
    CasePartitionLiteral,
    DatasetCaseContent,
    DatasetCaseFromMessage,
    DatasetCaseList,
    DatasetCaseRead,
    DatasetCaseUpdate,
    DatasetCreate,
    DatasetFileFormat,
    DatasetList,
    DatasetRead,
    DatasetSort,
    DatasetSourcePrivacy,
    DatasetStats,
    DatasetUpdate,
    DatasetVersionList,
    DatasetVersionRead,
    EditedCaseContent,
    StoredCaseContent,
)
from app.schemas.dataset_helpers import DatasetHelperDefaults, DatasetHelpers, DatasetHelpersRead
from app.schemas.resource_grant import as_visibility
from app.schemas.scoring import DatasetScoring, ExpectedToolCall
from app.services import dataset_files
from app.services.access import DATASET
from app.services.conversation import ConversationService
from app.services.exporting import MAX_EXPORT_ROWS, ExportResult, stamp
from app.services.model_outputs import model_outputs
from app.services.monetary import MonetaryService
from app.services.scorers import every_call_kept

logger = logging.getLogger(__name__)

# The most cases one dataset holds. The export cap, so every version of every
# dataset can always be exported whole.
from app.services.authz import (
    Action,
    AuthorizationService,
    DatasetTarget,
    Empty,
    PrincipalService,
    SeeAll,
)
from app.services.authz.list_reach import action_for, shareable_list_reach
from app.services.authz.types import Principal
from app.services.improvement_data import case_partition

MAX_CASES = MAX_EXPORT_ROWS


async def _authorized(db, ctx, dataset, perm) -> bool:
    action = action_for(DATASET.key, perm)
    if action is None:
        raise ValueError(f"No authz action mapped for dataset {perm}")
    principal = ctx
    decision = await AuthorizationService(db).authorize(
        principal, action, DatasetTarget(dataset_id=dataset.id, row=dataset)
    )
    return decision.allowed


_HELPER_AUTHORSHIP = {"instructions_updated_by", "instructions_updated_at"}
_MAX_REPLY_STEPS = 50
_MAX_EXPECTED_CALLS = 50


@dataclass(frozen=True)
class Authorship:
    """Whose words a case holds, kept on it and never shown.

    What an erasure finds a case by once the conversation or run it was taken
    from is gone.

    Attributes:
        asked_by: Who asked the case's question.
        history: Who wrote each turn of its history, in order; `None` for the
            agent's turns and for text a curator typed. Empty means nobody known.
        noted_by: Whose rating comment became its note.
    """

    asked_by: UUID | None = None
    history: tuple[UUID | None, ...] = ()
    noted_by: UUID | None = None

    def history_for(self, turns: int) -> list[UUID | None]:
        """One author per turn: these, or nobody known when they do not line up."""
        return list(self.history) if len(self.history) == turns else [None] * turns


def _name_taken(name: str) -> AlreadyExistsError:
    return AlreadyExistsError(
        message=f"A dataset named '{name}' already exists. Choose a different name.",
        details={"name": name},
    )


def _refuse_past_ceiling(held: int, adding: int) -> None:
    """Refuse a change that would take a dataset past :data:`MAX_CASES`.

    Raises:
        BadRequestError: Naming how many the dataset holds and how many were added.
    """
    if held + adding > MAX_CASES:
        raise BadRequestError(
            message=(
                f"A dataset holds at most {MAX_CASES} cases; this one has {held}. "
                "Split the cases across two datasets."
            ),
            details={"case_count": held, "adding": adding, "max_cases": MAX_CASES},
        )


def _read_import(content: bytes, fmt: DatasetFileFormat) -> list[tuple[dict[str, Any], int]]:
    """An import's cases as their rows' fields, each redacted, with how many values it
    redacted. Pure, and run in a thread."""
    return [redacted_case(case) for case in dataset_files.parse(content, fmt)]


@dataclass(frozen=True)
class GeneratedCase:
    """A generated case on its way into a dataset, with what it was drafted from."""

    content: DatasetCaseContent
    source_document_id: UUID | None = None
    source_run_id: UUID | None = None
    source_conversation_id: UUID | None = None
    source_message_id: UUID | None = None
    source_room_ids: tuple[UUID, ...] = ()


def _refuse_past_storage(used: int, adding: int) -> None:
    """Refuse new case revisions that would take the organization past what it may store.

    Every added or edited case is a stored revision, kept for the versions that
    hold it; removing a case stores nothing, so it is never refused.

    Raises:
        BadRequestError: Naming how many revisions are stored, how many this
            change adds and the ceiling, and what to do about it.
    """
    ceiling = settings.DATASET_MAX_VERSION_ROWS_PER_ORG
    if adding and used + adding > ceiling:
        raise BadRequestError(
            message=(
                f"This organization's datasets store {used:,} case revisions - every case "
                f"added and every edit, kept for the versions that hold them - and this "
                f"change would add {adding:,} more; the limit is {ceiling:,}. Delete "
                "datasets you no longer need, or ask the deployment's administrator to "
                "raise DATASET_MAX_VERSION_ROWS_PER_ORG."
            ),
            details={"version_rows": used, "adding": adding, "max_version_rows": ceiling},
        )


def proposals_hidden_from(ctx: Principal) -> str | None:
    """The origin of the proposed cases this caller may not read, if any.

    A draft from chats paraphrases what somebody else asked an agent, which only
    a reader of runs may see - the same gate drafting from chats takes.
    """
    return None if PrincipalService.holds(ctx, Perm.RUNS_VIEW) else CaseOrigin.CONVERSATION.value


def redact_credentials(text: str | None) -> tuple[str | None, int]:
    """The text with any credential replaced by a placeholder, and how many were."""
    if not text:
        return text, 0
    verdict = redact_secrets(text)
    if verdict.action != "replace" or not isinstance(verdict.replacement, str):
        return text, 0
    return verdict.replacement, verdict.replacement.count("[redacted:")


def redact_json(value: JsonValue) -> tuple[JsonValue, int]:
    """Every string in `value`, a key as much as a value, redacted as :func:`redact_credentials`
    redacts text, and how many were."""
    if isinstance(value, str):
        cleaned, found = redact_credentials(value)
        return cleaned, found
    if isinstance(value, list):
        items = [redact_json(item) for item in value]
        return [item for item, _ in items], sum(found for _, found in items)
    if isinstance(value, dict):
        redacted: dict[str, JsonValue] = {}
        total = 0
        for key, item in value.items():
            cleaned_key, key_found = redact_credentials(key)
            cleaned, found = redact_json(item)
            redacted[cleaned_key or key] = cleaned
            total += key_found + found
        return redacted, total
    return value, 0


def redacted_case(content: DatasetCaseContent) -> tuple[dict[str, Any], int]:
    """A case's fields ready for its row, with every credential in them redacted.

    Everything a model is later handed or a person exports: the turns, the
    answers, the note, the tags, the arguments an expected tool call is matched
    on and every parameter of a check. A check's `type` is left alone, because it
    names the rule rather than holding anything somebody wrote.
    """
    data = content.model_dump(mode="json")
    found = 0
    for field in ("input", "reference_answer", "counter_example", "note"):
        data[field], count = redact_credentials(data[field])
        found += count
    for turn in data["history"]:
        turn["content"], count = redact_credentials(turn["content"])
        found += count
    for call in data["expected_tool_calls"]:
        call["args"], count = redact_json(call["args"])
        found += count
    for check in data["checks"]:
        for key in [key for key in check if key != "type"]:
            check[key], count = redact_json(check[key])
            found += count
    data["tags"], count = redact_json(data["tags"])
    found += count
    return data, found


def _realigned(current: DatasetCase, history: list[dict[str, Any]]) -> tuple[UUID | None, ...]:
    """The authors of an edited history.

    A turn kept from the revision it edits keeps its author, wherever it moved.
    A turn that matches none keeps the author of an unmatched turn that stood in
    its place with the same role - a curator touching up somebody's words leaves
    them that person's - and is the curator's only where nothing stood.
    """
    earlier = list(zip(current.history, current.history_author_ids, strict=True))
    left = set(range(len(earlier)))
    authors: list[UUID | None] = [None] * len(history)
    unmatched: list[int] = []
    for position, turn in enumerate(history):
        same = next(
            (
                index
                for index in sorted(left)
                if earlier[index][0].get("role") == turn.get("role")
                and earlier[index][0].get("content") == turn.get("content")
            ),
            None,
        )
        if same is None:
            unmatched.append(position)
        else:
            left.discard(same)
            authors[position] = earlier[same][1]
    for position in unmatched:
        if position in left and earlier[position][0].get("role") == history[position].get("role"):
            left.discard(position)
            authors[position] = earlier[position][1]
    return tuple(authors)


def _case_read(case: DatasetCase) -> DatasetCaseRead:
    return DatasetCaseRead.model_validate(case)


def _version_read(version: DatasetVersion) -> DatasetVersionRead:
    return DatasetVersionRead.model_validate(version)


type RunNeed = Literal["runs:view", "datasets:run"]


def _run_needs(ctx: Principal, *, may_run: bool) -> list[RunNeed]:
    """What the caller lacks to run a dataset: starting an eval or scoring needs both."""
    needs: list[RunNeed] = []
    if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
        needs.append("runs:view")
    if not may_run:
        needs.append("datasets:run")
    return needs


def _dataset_read(
    dataset: Dataset,
    *,
    can_edit: bool,
    run_needs: list[RunNeed],
    judge_name: str | None,
    stats: DatasetStats | None = None,
    pending: int = 0,
) -> DatasetRead:
    return DatasetRead(
        stats=stats or DatasetStats(),
        improvement_holdout_share=dataset.improvement_holdout_share,
        judge_name=judge_name,
        id=dataset.id,
        name=dataset.name,
        description=dataset.description,
        visibility=as_visibility(dataset.visibility),
        owner_user_id=dataset.owner_user_id,
        agent_id=dataset.agent_id,
        skill_id=dataset.skill_id,
        latest_version=dataset.latest_version,
        case_count=dataset.case_count,
        can_edit=can_edit,
        can_run=not run_needs,
        run_needs=run_needs,
        pending_proposals=pending if can_edit else 0,
        scoring=DatasetScoring.model_validate(dataset.scoring),
        helper_settings=DatasetHelpersRead.model_validate(dataset.helper_settings or {}),
        helper_defaults=DatasetHelperDefaults(
            judge=JUDGE.instructions,
            generator=CASE_GENERATOR.instructions,
            improver=IMPROVER.instructions,
        ),
        created_at=dataset.created_at,
        updated_at=dataset.updated_at,
    )


class DatasetService:
    """Manage an organization's datasets and their versioned cases."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(
        self, ctx: Principal, dataset_id: UUID, *, perm: Perm = Perm.DATASETS_VIEW
    ) -> Dataset:
        """One dataset the caller may exercise `perm` on.

        Raises:
            NotFoundError: When it does not exist, belongs to another organization,
                or the caller cannot view it.
            AuthorizationError: A visible dataset needs the named permission.
        """
        dataset = await dataset_repo.get(self.db, dataset_id, organization_id=ctx.organization_id)
        if dataset is None:
            raise NotFoundError(message="Dataset not found")
        await self._require_access(ctx, dataset, perm)
        return dataset

    async def _require_access(self, ctx: Principal, dataset: Dataset, perm: Perm) -> None:
        if not await _authorized(self.db, ctx, dataset, perm):
            if perm is not Perm.DATASETS_VIEW and await _authorized(
                self.db, ctx, dataset, Perm.DATASETS_VIEW
            ):
                raise AuthorizationError(
                    message=f"Needs {perm.value}", details={"permission": perm.value}
                )
            raise NotFoundError(message="Dataset not found")

    async def _can_edit(self, ctx: Principal, dataset: Dataset) -> bool:
        return await _authorized(self.db, ctx, dataset, Perm.DATASETS_EDIT)

    async def _pending(self, ctx: Principal, dataset_ids: list[UUID]) -> dict[UUID, int]:
        return await case_generation_repo.count_pending(
            self.db,
            dataset_ids,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
            without_origin=proposals_hidden_from(ctx),
        )

    async def _stats(self, ctx: Principal, datasets: list[Dataset]) -> dict[UUID, DatasetStats]:
        return await dataset_repo.case_stats(
            self.db, [dataset.id for dataset in datasets], organization_id=ctx.organization_id
        )

    async def _judge_names(self, ctx: Principal, datasets: list[Dataset]) -> dict[UUID, str]:
        """Each dataset's judge by name: the one it picked, or the seeded default.

        A read never seeds, so before the default judge exists a dataset that
        picked none has no name here, as one whose judge was deleted has none.
        """
        picked = {
            dataset.id: DatasetScoring.model_validate(dataset.scoring).judge.agent_id
            for dataset in datasets
        }
        judges = await agent_repo.get_many(
            self.db,
            [agent_id for agent_id in set(picked.values()) if agent_id is not None],
            organization_id=ctx.organization_id,
        )
        default = (
            await agent_repo.get_system(self.db, organization_id=ctx.organization_id, key=JUDGE.key)
            if None in picked.values()
            else None
        )
        names: dict[UUID, str] = {}
        for dataset_id, agent_id in picked.items():
            judge = default if agent_id is None else judges.get(agent_id)
            if judge is not None:
                names[dataset_id] = judge.name
        return names

    async def read(self, ctx: Principal, dataset_id: UUID) -> DatasetRead:
        return await self.describe(ctx, await self.get(ctx, dataset_id))

    async def describe(self, ctx: Principal, dataset: Dataset) -> DatasetRead:
        """Serialize the row already authorized for this read or write."""
        can_edit = await self._can_edit(ctx, dataset)
        pending = (await self._pending(ctx, [dataset.id])).get(dataset.id, 0) if can_edit else 0
        stats = await self._stats(ctx, [dataset])
        judges = await self._judge_names(ctx, [dataset])
        return _dataset_read(
            dataset,
            can_edit=can_edit,
            run_needs=_run_needs(
                ctx,
                may_run=await _authorized(self.db, ctx, dataset, Perm.DATASETS_RUN),
            ),
            judge_name=judges.get(dataset.id),
            stats=stats.get(dataset.id),
            pending=pending,
        )

    async def _listing_query(
        self,
        ctx: Principal,
        *,
        shared_with_me: bool,
        editable: bool,
        runnable: bool,
        search: str | None,
        judge_id: UUID | None,
        judge_is_default: bool,
        agent_id: UUID | None,
        asking: str | None,
        sort: DatasetSort,
    ) -> Select[Dataset] | None:
        """Authorized product select for listing, or `None` when the caller lists nothing."""
        if ctx.is_anonymous:
            return None
        principal = ctx
        shared_org_ids: list[UUID] = []
        if shared_with_me:
            # Product narrowing: org-visible or granted, never the caller's own.
            shared_org_ids = await resource_grant_repo.list_shared_ids(
                self.db,
                organization_id=ctx.organization_id,
                subject_user_id=ctx.subject_id,
                resource_type=DATASET.key,
            )
        edit_scope = PrincipalService.scope_for(ctx, Perm.DATASETS_EDIT) if editable else None
        run_scope = PrincipalService.scope_for(ctx, Perm.DATASETS_RUN) if runnable else None
        edit_ids: Sequence[UUID] = ()
        run_ids: Sequence[UUID] = ()
        if editable:
            edit_reach = await shareable_list_reach(
                self.db,
                principal,
                resource_type_key=DATASET.key,
                perm=Perm.DATASETS_EDIT,
            )
            if edit_reach not in (Empty, SeeAll):
                edit_ids = list(edit_reach)
        if runnable:
            run_reach = await shareable_list_reach(
                self.db,
                principal,
                resource_type_key=DATASET.key,
                perm=Perm.DATASETS_RUN,
            )
            if run_reach not in (Empty, SeeAll):
                run_ids = list(run_reach)
        q = dataset_repo.listing_select(
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            shared_with_me=shared_with_me,
            shared_ids=shared_org_ids,
            edit_scope=edit_scope,
            edit_ids=edit_ids,
            run_scope=run_scope,
            run_ids=run_ids,
            search=search,
            judge_id=judge_id,
            judge_is_default=judge_is_default,
            agent_id=agent_id,
            asking=asking,
            sort=sort,
        )
        return await AuthorizationService(self.db).filter_query(principal, Action.DATASETS_VIEW, q)

    async def list_readable(
        self,
        ctx: Principal,
        *,
        shared_with_me: bool = False,
        editable: bool = False,
        runnable: bool = False,
        search: str | None = None,
        judge_id: UUID | None = None,
        agent_id: UUID | None = None,
        asked_by_run: UUID | None = None,
        sort: DatasetSort = "name",
        skip: int = 0,
        limit: int = 50,
    ) -> DatasetList:
        """A page of the datasets this caller may see, each saying whether they may edit it.

        `judge_id` narrows to the datasets that judge grades: those that picked
        it, and for the seeded default judge those that picked none. `agent_id`
        narrows to the datasets that test that agent: made for it, checked by one
        of its eval suites, or run against it. `runnable`
        narrows to those the caller holds `datasets:run` on that hold a case to
        run, so "is there one to run" is the `total` of one row. It does not ask
        for `runs:view`, which starting an eval also needs: a reader missing only
        that is shown a disabled start, saying why, and needs to know a dataset
        is there to be told so - such a row reads `can_run` false.
        `asked_by_run` narrows to those whose newest version holds a case asking
        that run's question - read from the run, so the question itself never
        travels in a URL. A run the caller may not read narrows to nothing.

        Scoped like every shared resource: a role reaching the whole organization
        lists everything, anyone else their own, the org-visible ones and those
        shared with them - the set authorize admits one row at a
        time. `can_edit` costs one grant query for the page, not one per row.
        """
        asking = None
        if asked_by_run is not None:
            asking = await self._question_of(ctx, asked_by_run)
            if asking is None:
                return DatasetList(items=[], total=0)
        judge_is_default = judge_id is not None and await self._is_default_judge(ctx, judge_id)
        q = await self._listing_query(
            ctx,
            shared_with_me=shared_with_me,
            editable=editable,
            runnable=runnable,
            search=search,
            judge_id=judge_id,
            judge_is_default=judge_is_default,
            agent_id=agent_id,
            asking=asking,
            sort=sort,
        )
        if q is None:
            return DatasetList(items=[], total=0)
        items, total = await dataset_repo.page_listing(self.db, q, skip=skip, limit=limit)
        principal = ctx
        authz = AuthorizationService(self.db)
        may_edit = await authz.accessible_ids(principal, Action.DATASETS_EDIT, items)
        may_run = await authz.accessible_ids(principal, Action.DATASETS_RUN, items)
        pending = await self._pending(ctx, [item.id for item in items if item.id in may_edit])
        stats = await self._stats(ctx, items)
        judges = await self._judge_names(ctx, items)
        return DatasetList(
            items=[
                _dataset_read(
                    item,
                    can_edit=item.id in may_edit,
                    run_needs=_run_needs(ctx, may_run=item.id in may_run),
                    judge_name=judges.get(item.id),
                    stats=stats.get(item.id),
                    pending=pending.get(item.id, 0),
                )
                for item in items
            ],
            total=total,
        )

    async def _question_of(self, ctx: Principal, run_id: UUID) -> str | None:
        """The question one run answered, for a caller who may read the run.

        None for a run of another organization, one the caller may not read -
        reading a run takes `runs:view`, as its transcript does - or one that
        kept no question. Redacted as a case's input is when it is stored, so a
        question holding a credential still finds the case taken from it.
        """
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            return None
        question = await conversation_repo.question_of_run(
            self.db, run_id=run_id, organization_id=ctx.organization_id
        )
        return redact_credentials(question)[0]

    async def _is_default_judge(self, ctx: Principal, agent_id: UUID) -> bool:
        default = await agent_repo.get_system(
            self.db, organization_id=ctx.organization_id, key=JUDGE.key
        )
        return default is not None and default.id == agent_id

    async def _refuse_taken_name(self, ctx: Principal, name: str) -> None:
        if await dataset_repo.get_by_name(self.db, name, organization_id=ctx.organization_id):
            raise _name_taken(name)

    async def create(
        self,
        ctx: Principal,
        data: DatasetCreate,
        *,
        agent_id: UUID | None = None,
        skill_id: UUID | None = None,
    ) -> DatasetRead:
        """An empty dataset, visible to the whole organization unless `data` says otherwise.

        `agent_id` names the agent it is made to test, for the caller that made it
        for one; the caller has checked that agent is theirs to see. `skill_id` makes
        it that skill's own test questions, for a caller that may edit the skill.
        """
        await self._refuse_taken_name(ctx, data.name)
        try:
            # A savepoint, because the check above is a read two requests can both
            # pass: the loser's insert then meets `uq_dataset_org_name` and answers
            # 409 like the check would have, rather than 500.
            async with self.db.begin_nested():
                dataset = await dataset_repo.create(
                    self.db,
                    organization_id=ctx.organization_id,
                    owner_user_id=ctx.subject_id,
                    name=data.name,
                    description=data.description,
                    visibility=data.visibility,
                    agent_id=agent_id,
                    skill_id=skill_id,
                    improvement_holdout_share=data.improvement_holdout_share,
                )
        except IntegrityError:
            raise _name_taken(data.name) from None
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="dataset.created",
            target_type="dataset",
            target_id=str(dataset.id),
            details={"name": dataset.name},
        )
        return await self.describe(ctx, dataset)

    async def update(self, ctx: Principal, dataset_id: UUID, data: DatasetUpdate) -> DatasetRead:
        """Update dataset metadata and helper settings without changing its case version."""
        changes_helpers = "helper_settings" in data.model_fields_set
        dataset = (
            await self._locked(ctx, dataset_id)
            if changes_helpers
            else await self.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        )
        if (
            dataset.skill_id is not None
            and data.improvement_holdout_share is not None
            and data.improvement_holdout_share != 1
        ):
            raise refused_field(
                "improvement_holdout_share",
                "Every question of a skill's own test set is held out, so its share stays 1",
            )
        update_data = writable(data, over=Dataset)
        if changes_helpers:
            kept = DatasetHelpers.model_validate(dataset.helper_settings or {})
            if data.helper_settings is None:
                kept = DatasetHelpers()
            else:
                for name, helper, current in (
                    ("generator", data.helper_settings.generator, kept.generator),
                    ("improver", data.helper_settings.improver, kept.improver),
                ):
                    if name in data.helper_settings.model_fields_set:
                        changes = helper.model_dump(exclude_unset=True, exclude=_HELPER_AUTHORSHIP)
                        merged = current.model_copy(update=changes)
                        if (
                            "instructions" in changes
                            and changes["instructions"] != current.instructions
                        ):
                            merged = merged.model_copy(
                                update={
                                    "instructions_updated_by": ctx.subject_id,
                                    "instructions_updated_at": datetime.now(UTC),
                                }
                            )
                        setattr(kept, name, merged)
            update_data["helper_settings"] = kept.model_dump(mode="json")
        if data.helper_settings is not None:
            for name, helper in (
                ("generator", data.helper_settings.generator),
                ("improver", data.helper_settings.improver),
            ):
                if helper.model_profile_id is None:
                    continue
                profile = await credential_repo.get_profile(
                    self.db, helper.model_profile_id, organization_id=ctx.organization_id
                )
                if profile is None:
                    raise refused_field(
                        f"helper_settings.{name}.model_profile_id",
                        "Choose a model from this organization",
                    )
                if not model_outputs(
                    profile.provider, profile.model, base_url=profile.base_url
                ).chat:
                    raise refused_field(
                        f"helper_settings.{name}.model_profile_id",
                        "Choose a model that answers messages",
                    )
        if "name" in update_data and update_data["name"] != dataset.name:
            await self._refuse_taken_name(ctx, update_data["name"])
        try:
            async with self.db.begin_nested():
                updated = await dataset_repo.update(
                    self.db, dataset=dataset, update_data=update_data
                )
        except IntegrityError:
            raise _name_taken(update_data["name"]) from None
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="dataset.updated",
            target_type="dataset",
            target_id=str(dataset.id),
            details={"name": updated.name, "fields": sorted(update_data)},
        )
        return await self.describe(ctx, updated)

    async def delete(self, ctx: Principal, dataset_id: UUID) -> None:
        """Delete a dataset with every version and case it held.

        Raises:
            EvalSuiteInUseError: An eval suite checking it guards an environment;
                its suites would go with it and leave that environment unguarded.
        """
        dataset = await self._locked(ctx, dataset_id)
        name = dataset.name
        guarded = await promotion_gate_repo.guarded_by_dataset(
            self.db, dataset.id, organization_id=ctx.organization_id
        )
        if guarded:
            names = ", ".join(environment.name for environment in guarded)
            raise EvalSuiteInUseError(
                message=(
                    f"'{name}' is checked by eval suites that guard {names}. "
                    "Take them off there before deleting it."
                ),
                details={"dataset_id": dataset.id, "environments": [e.id for e in guarded]},
            )
        await resource_grant_repo.delete_for_resource(
            self.db,
            organization_id=ctx.organization_id,
            resource_type=DATASET.key,
            resource_id=dataset.id,
        )
        await case_key_draft_repo.delete_for_dataset(
            self.db, organization_id=ctx.organization_id, dataset_id=dataset.id
        )
        await dataset_repo.delete(self.db, dataset)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="dataset.deleted",
            target_type="dataset",
            target_id=str(dataset_id),
            details={"name": name},
        )

    async def list_versions(
        self, ctx: Principal, dataset_id: UUID, *, skip: int = 0, limit: int = 50
    ) -> DatasetVersionList:
        dataset = await self.get(ctx, dataset_id)
        items, total = await dataset_repo.list_versions(
            self.db, dataset.id, organization_id=ctx.organization_id, skip=skip, limit=limit
        )
        return DatasetVersionList(items=[_version_read(item) for item in items], total=total)

    async def _version(
        self, ctx: Principal, dataset: Dataset, number: int | None
    ) -> DatasetVersion | None:
        """The version asked for, the newest when none is, or `None` before any exists.

        Raises:
            NotFoundError: For a number the dataset never reached.
        """
        wanted = dataset.latest_version if number is None else number
        if wanted == 0 and number is None:
            return None
        version = await dataset_repo.get_version(
            self.db, dataset.id, wanted, organization_id=ctx.organization_id
        )
        if version is None:
            raise NotFoundError(
                message="This dataset has no such version",
                details={"dataset_id": dataset.id, "version": number},
            )
        return version

    async def list_cases(
        self,
        ctx: Principal,
        dataset_id: UUID,
        *,
        version: int | None = None,
        skip: int = 0,
        limit: int = 50,
        same_input: str | None = None,
    ) -> DatasetCaseList:
        """A page of the cases one version holds - the newest version unless one is named.

        `same_input` narrows to the cases asking that question, as a new case is
        checked for one already there; `total` then counts every match.
        A case the caller reads masked is never a match, so a guess cannot be
        confirmed against a question they may not read.
        It is redacted as a case's input is when stored, so a question holding a
        credential still finds the case asking it.
        """
        dataset = await self.get(ctx, dataset_id)
        held = await self._version(ctx, dataset, version)
        if held is None:
            return DatasetCaseList(items=[], total=0, version=0)
        if same_input is None:
            cases = await dataset_repo.list_cases(
                self.db, held.id, organization_id=ctx.organization_id, skip=skip, limit=limit
            )
            total = held.case_count
        else:
            matches = await dataset_repo.list_cases(
                self.db,
                held.id,
                organization_id=ctx.organization_id,
                limit=None,
                same_input=redact_credentials(same_input)[0],
            )
            masked = await self.masked_case_ids(ctx, matches)
            readable = [case for case in matches if case.id not in masked]
            cases, total = readable[skip : skip + limit], len(readable)
        return DatasetCaseList(
            items=await self.case_reads(ctx, cases), total=total, version=held.number
        )

    async def case_reads(
        self, ctx: Principal, cases: Sequence[DatasetCase]
    ) -> list[DatasetCaseRead]:
        """Apply conversation privacy to public case reads, including historical versions and exports.

        Internal execution reads repository revisions directly; this mask never changes stored content.
        Access is checked once per source conversation in the batch, including shares and project access.
        A removed source fails closed, since no conversation remains to authorize.
        """
        reads = [_case_read(case) for case in cases]
        masked = await self.masked_case_ids(ctx, cases)
        for case, read in zip(cases, reads, strict=True):
            if case.id not in masked:
                continue
            read.input = "Source unavailable or origin unverified"
            read.history = []
            read.reference_answer = None
            read.counter_example = None
            read.expected_tool_calls = []
            read.checks = []
            read.note = None
            read.masked = True
        return reads

    async def masked_case_ids(self, ctx: Principal, cases: Sequence[DatasetCase]) -> set[UUID]:
        """The revisions among `cases` this caller reads masked: taken from a conversation
        they may not open. Anything computed over case text for this caller leaves them out,
        or it would confirm what the mask hides.

        The flag also conservatively protects legacy generated revisions of unknown
        origin. Source and conversation links protect a revision from an older writer;
        the upgrade requires old writers to stop before its backfill runs.
        """
        # A generator can draw on several rooms without citing any one of
        # them. Retain all of those restrictions alongside the cited chat.
        rooms = {
            room
            for case in cases
            if case.from_room
            for room in case.source_room_ids
            if room is not None
        }
        memberships = (
            await conversation_member_repo.roles_of(
                self.db, user_id=ctx.user_id, conversation_ids=rooms
            )
            if ctx.user_id is not None
            and rooms
            and await organization_repo.rooms_enabled(self.db, ctx.organization_id)
            else {}
        )
        hidden = {
            case.id
            for case in cases
            if case.from_room and any(room not in memberships for room in case.source_room_ids)
        }
        if PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            return hidden
        readable = await ConversationService(self.db).readable(
            ctx,
            {case.source_conversation_id for case in cases if case.source_conversation_id},
        )
        return hidden | {
            case.id
            for case in cases
            if (
                case.from_conversation
                or case.source == CaseSource.CONVERSATION.value
                or case.source_conversation_id is not None
            )
            and case.source_conversation_id not in readable
        }

    async def _case_conversation(
        self, ctx: Principal, message: Message, *, reads_runs: bool
    ) -> Conversation | None:
        """A run reviewer still needs membership to copy anything out of a room, or out of a
        chat that quotes one."""
        try:
            conversation = await ConversationService(self.db).get_conversation(
                message.conversation_id,
                organization_id=ctx.organization_id,
                user_id=None if reads_runs else ctx.subject_id,
                ctx=ctx,
                include_favourite=False,
            )
        except NotFoundError:
            return None
        if reads_runs and not await conversation_repo.may_review_transcript(
            self.db,
            conversation.id,
            organization_id=ctx.organization_id,
            reader_id=ctx.user_id,
        ):
            return None
        return conversation

    async def source_privacy(self, ctx: Principal, message_id: UUID) -> DatasetSourcePrivacy:
        """Warn before a curator copies another person's private conversation.

        Uses the same source access as Add to dataset, and exposes no owner metadata
        unless the caller may read the conversation or its recorded runs. A message
        in another organization, or in a conversation the caller may not read, is
        refused exactly as an unknown id is, so neither its existence nor its
        conversation can be probed.
        """
        message = await conversation_repo.get_message_by_id(self.db, message_id)
        if message is None or (
            not PrincipalService.holds(ctx, Perm.RUNS_VIEW) and ctx.user_id is None
        ):
            raise NotFoundError(message="Message not found")
        conversation = await self._case_conversation(
            ctx, message, reads_runs=PrincipalService.holds(ctx, Perm.RUNS_VIEW)
        )
        if conversation is None:
            raise NotFoundError(message="Message not found")
        private = (
            conversation.project_id is None
            and conversation.user_id is not None
            and conversation.user_id != ctx.subject_id
        )
        owner = (
            await user_repo.get_by_id(self.db, conversation.user_id)
            if private and conversation.user_id
            else None
        )
        return DatasetSourcePrivacy(
            private_to_other=private, owner_name=owner.full_name if owner else None
        )

    async def _mint(
        self,
        ctx: Principal,
        dataset: Dataset,
        *,
        change: DatasetChange,
        previous: DatasetVersion | None,
        added: list[DatasetCase] | None = None,
        replaced: tuple[DatasetCase, DatasetCase, int] | None = None,
        removed: DatasetCase | None = None,
        redacted: int = 0,
    ) -> DatasetVersion:
        """Write the next version: the previous one's cases, with this change applied.

        The caller holds the dataset's row lock (:func:`dataset_repo.lock`) and
        read `previous` under it, so the number minted and the revisions closed
        are the ones no other edit can have moved. Nothing is copied: the new
        revisions are placed in this version, and the ones it leaves out are
        closed at it, which no earlier version can see.

        Args:
            added: New revisions, appended after the last case in order.
            replaced: `(old, new, position)` - an edit, kept where the old one was.
            removed: The revision a deletion leaves out.

        Raises:
            BadRequestError: When the change would take the dataset past
                :data:`MAX_CASES`, or the organization past
                `DATASET_MAX_VERSION_ROWS_PER_ORG` stored case revisions.
        """
        added = added or []
        before = previous.case_count if previous is not None else 0
        count = before + len(added) - (1 if removed is not None else 0)
        number = dataset.latest_version + 1
        _refuse_past_ceiling(before, len(added))
        new_revisions = [*added, *([replaced[1]] if replaced is not None else [])]
        if new_revisions:
            # Held to the commit, before counting: the dataset's own lock does not
            # stop an edit of another dataset reading the same count.
            await hold_subject(
                self.db, LockScope.DATASET_REVISIONS_PER_ORGANIZATION, ctx.organization_id
            )
            _refuse_past_storage(
                await dataset_repo.stored_revisions(self.db, organization_id=ctx.organization_id),
                len(new_revisions),
            )
        next_position = (
            await dataset_repo.last_position(
                self.db, previous.id, organization_id=ctx.organization_id
            )
            + 1
            if previous is not None
            else 0
        )
        if replaced is not None:
            replaced[1].position = replaced[2]
        for index, case in enumerate(added):
            case.position = next_position + index
        for revision in new_revisions:
            revision.added_in = number
        if new_revisions:
            await dataset_repo.add_cases(self.db, new_revisions)
        await dataset_repo.close_revisions(
            self.db,
            [case.id for case in (removed, replaced[0] if replaced else None) if case],
            organization_id=ctx.organization_id,
            at=number,
        )

        version = await dataset_repo.create_version(
            self.db,
            dataset_id=dataset.id,
            organization_id=ctx.organization_id,
            number=number,
            case_count=count,
            change=change.value,
            changed_cases=len(added) + (1 if replaced or removed else 0),
            created_by_user_id=ctx.subject_id,
        )

        await dataset_repo.update(
            self.db,
            dataset=dataset,
            update_data={
                "latest_version": version.number,
                "case_count": count,
            },
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="dataset.version_created",
            target_type="dataset",
            target_id=str(dataset.id),
            details={
                "name": dataset.name,
                "version": version.number,
                "change": change.value,
                "changed_cases": version.changed_cases,
                "redacted_secrets": redacted,
            },
        )
        return version

    async def _locked(self, ctx: Principal, dataset_id: UUID) -> Dataset:
        """The dataset locked for minting, once the caller is known to may edit it."""
        dataset = await dataset_repo.lock(self.db, dataset_id, organization_id=ctx.organization_id)
        if dataset is None:
            raise NotFoundError(message="Dataset not found")
        await self._require_access(ctx, dataset, Perm.DATASETS_EDIT)
        return dataset

    def _revision(
        self,
        ctx: Principal,
        dataset: Dataset,
        fields: dict[str, Any],
        *,
        source: CaseSource,
        case_id: UUID | None = None,
        authorship: Authorship = Authorship(),
        partition: CasePartitionLiteral | None = None,
        **provenance: UUID | None,
    ) -> DatasetCase:
        identity = case_id or uuid.uuid4()
        chat = ("source_run_id", "source_conversation_id", "source_message_id")
        return DatasetCase(
            id=uuid.uuid4(),
            dataset_id=dataset.id,
            organization_id=ctx.organization_id,
            case_id=identity,
            improvement_partition=partition
            or ("holdout" if dataset.skill_id is not None else None)
            or case_partition(identity, dataset.improvement_holdout_share),
            source=source.value,
            created_by_user_id=ctx.subject_id,
            asked_by_user_id=authorship.asked_by,
            history_author_ids=authorship.history_for(len(fields.get("history") or [])),
            noted_by_user_id=authorship.noted_by,
            from_conversation=source is CaseSource.CONVERSATION
            or authorship.asked_by is not None
            or authorship.noted_by is not None
            or any(author is not None for author in authorship.history)
            or any(provenance.get(link) is not None for link in chat),
            **fields,
            **provenance,
        )

    async def _add(
        self,
        ctx: Principal,
        dataset_id: UUID,
        content: DatasetCaseContent,
        *,
        source: CaseSource,
        authorship: Authorship = Authorship(),
        **provenance: UUID | None,
    ) -> DatasetCaseRead:
        dataset = await self._locked(ctx, dataset_id)
        previous = await self._version(ctx, dataset, None)
        message_id = provenance.get("source_message_id")
        if message_id is not None and previous is not None:
            # Checked again under the lock: two requests for the same answer
            # both pass the check made before it, and the second would add a twin.
            await self._refuse_held_answer(ctx, previous, message_id)
        content = content.model_copy(
            update={
                "checks": await MonetaryService(self.db).checks(ctx.organization_id, content.checks)
            }
        )
        fields, redacted = redacted_case(content)
        case = self._revision(
            ctx, dataset, fields, source=source, authorship=authorship, partition=None, **provenance
        )
        await self._mint(
            ctx,
            dataset,
            change=DatasetChange.ADD,
            previous=previous,
            added=[case],
            redacted=redacted,
        )
        return _case_read(case)

    async def add_case(
        self, ctx: Principal, dataset_id: UUID, data: DatasetCaseContent
    ) -> DatasetCaseRead:
        """Add a case written by hand, as a new version."""
        return await self._add(ctx, dataset_id, data, source=CaseSource.MANUAL)

    async def add_reviewed_case(
        self,
        ctx: Principal,
        dataset_id: UUID,
        data: DatasetCaseContent,
        *,
        asked_by: UUID,
        source_run_id: UUID | None,
        source_conversation_id: UUID | None,
    ) -> DatasetCaseRead:
        """Add a case a person reviewed from their own memory, as a new version.

        The person is recorded as who asked it, which is what an erasure finds the
        case by. The run and conversation it came from are linked only while they
        still exist in this organization.

        Account deletion takes the user row before the personal-data lock and then
        what the person owns, so both are held here before the dataset is locked:
        the other order can deadlock against a deletion of the dataset's owner.

        Raises:
            NotFoundError: For a dataset the caller may not edit.
            ConcurrentChangeError: The person's account was erased meanwhile.
        """
        await self.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        await user_repo.hold_key_share(self.db, [asked_by])
        await hold_subject(self.db, LockScope.PERSONAL_DATA_PER_USER, asked_by)
        if not await user_repo.existing_ids(self.db, [asked_by]):
            raise ConcurrentChangeError(
                message="Your account is being erased, so nothing was added to the dataset.",
                details={"user_id": asked_by},
            )
        run_id, conversation_id = await dataset_repo.hold_case_sources(
            self.db,
            organization_id=ctx.organization_id,
            run_id=source_run_id,
            conversation_id=source_conversation_id,
        )
        return await self._add(
            ctx,
            dataset_id,
            data,
            source=CaseSource.MANUAL,
            authorship=Authorship(asked_by=asked_by),
            source_run_id=run_id,
            source_conversation_id=conversation_id,
        )

    async def lock_for_edit(self, ctx: Principal, dataset_id: UUID) -> Dataset:
        """The dataset, locked until the transaction ends, for a caller who may edit it.

        For work that must read something under the same lock a version is
        minted under, before handing what it read to :meth:`add_generated`.

        Raises:
            NotFoundError: As :meth:`get` does, for a dataset the caller may not edit.
        """
        return await self._locked(ctx, dataset_id)

    async def hold_generated_sources(self, ctx: Principal, cases: list[GeneratedCase]) -> None:
        """Hold source accounts and their erasure locks before claiming proposed cases.

        Account deletion takes user rows before personal-data locks. Use that
        same order, before the dataset/proposal locks, so a deletion either sees
        the accepted cases or finishes before they can be claimed.
        """
        people: set[UUID] = set()
        for case in cases:
            authors = await self._generated_from(ctx, case)
            people.update(
                person
                for person in (authors.asked_by, authors.noted_by, *authors.history)
                if person is not None
            )
        if not people:
            return
        ordered = sorted(people)
        await user_repo.hold_key_share(self.db, ordered)
        for person in ordered:
            await hold_subject(self.db, LockScope.PERSONAL_DATA_PER_USER, person)
        if await user_repo.existing_ids(self.db, ordered) != people:
            raise ConcurrentChangeError(
                message="A proposed case's source account was erased. Reload the proposed cases."
            )

    async def add_generated(
        self, ctx: Principal, dataset: Dataset, cases: list[GeneratedCase]
    ) -> DatasetVersionRead:
        """Add generated cases a person accepted, as one new version.

        `dataset` comes from :meth:`lock_for_edit` in this transaction. Every case
        is redacted again on the way in, because a reviewer may have edited it.
        """
        previous = await self._version(ctx, dataset, None)
        revisions: list[DatasetCase] = []
        redacted = 0
        monetary = MonetaryService(self.db)
        for case in cases:
            content = case.content.model_copy(
                update={"checks": await monetary.checks(ctx.organization_id, case.content.checks)}
            )
            fields, found = redacted_case(content)
            redacted += found
            revision = self._revision(
                ctx,
                dataset,
                fields,
                source=CaseSource.SYNTHETIC,
                authorship=await self._generated_from(ctx, case),
                source_document_id=case.source_document_id,
                source_run_id=case.source_run_id,
                source_conversation_id=case.source_conversation_id,
                source_message_id=case.source_message_id,
            )
            revision.generated_room_ids = list(case.source_room_ids) or None
            revision.from_room = bool(case.source_room_ids)
            revisions.append(revision)
        version = await self._mint(
            ctx,
            dataset,
            change=DatasetChange.GENERATE,
            previous=previous,
            added=revisions,
            redacted=redacted,
        )
        return _version_read(version)

    async def _generated_from(self, ctx: Principal, case: GeneratedCase) -> Authorship:
        """Whose words a drafted case paraphrases: the question it was drafted from, whose
        thread its earlier turns came from, and whose comment its note repeats."""
        asked_by: UUID | None = None
        if case.source_message_id is not None:
            message = await conversation_repo.get_message_by_id(self.db, case.source_message_id)
            if message is not None:  # pragma: no branch - a gone message fails the insert's FK
                conversation = await conversation_repo.get_conversation_by_id(
                    self.db, message.conversation_id
                )
                if conversation is not None and conversation.organization_id == ctx.organization_id:
                    asked_by = (
                        await self._speakers(
                            [message],
                            owner=conversation.user_id,
                            in_project=conversation.project_id is not None,
                        )
                    ).get(message.id)
        if asked_by is None and case.source_run_id is not None:
            asked_by = await personal_data_repo.asker_of(
                self.db, case.source_run_id, organization_id=ctx.organization_id
            )
        note = case.content.note
        return Authorship(
            asked_by=asked_by,
            history=tuple(
                asked_by if turn.role == "user" else None for turn in case.content.history
            ),
            noted_by=(
                None
                if note is None or case.source_run_id is None
                else await self._noter_of(ctx, case.source_run_id, note)
            ),
        )

    async def _noter_of(self, ctx: Principal, run_id: UUID, note: str) -> UUID | None:
        """Who wrote a case's note: a comment on the run's answer, or its `bad` outcome."""
        rater = await message_rating_repo.noter_of(
            self.db, run_id, note, organization_id=ctx.organization_id
        )
        if rater is not None:
            return rater
        outcome = (
            await run_outcome_repo.bad_notes_for_runs(
                self.db, [run_id], organization_id=ctx.organization_id
            )
        ).get(run_id)
        return outcome[1] if outcome is not None and outcome[0] == note.strip() else None

    async def _held_case(
        self, ctx: Principal, dataset: Dataset, case_id: UUID
    ) -> tuple[DatasetVersion, DatasetCase, int]:
        previous = await self._version(ctx, dataset, None)
        found = (
            await dataset_repo.find_case(
                self.db, previous.id, case_id, organization_id=ctx.organization_id
            )
            if previous is not None
            else None
        )
        if previous is None or found is None:
            raise NotFoundError(
                message="The dataset's newest version holds no such case",
                details={"dataset_id": dataset.id, "case_id": case_id},
            )
        return previous, found[0], found[1]

    async def editable_case(
        self, ctx: Principal, dataset_id: UUID, case_id: UUID
    ) -> tuple[Dataset, DatasetCase]:
        """The dataset and its newest revision of a case, for an editor who can read its text.

        Raises:
            NotFoundError: As :meth:`get` does, or when the newest version holds no
                such case.
            AuthorizationError: Without `datasets:edit`, or when the case's text is
                masked because its source conversation is not readable.
        """
        dataset = await self.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        _, current, _ = await self._held_case(ctx, dataset, case_id)
        [visible] = await self.case_reads(ctx, [current])
        if visible.masked:
            raise AuthorizationError(
                message="The source conversation must be readable before its text can be read",
                details={"permission": "runs:view"},
            )
        return dataset, current

    async def read_case(
        self, ctx: Principal, dataset_id: UUID, case_id: UUID, *, version: int | None = None
    ) -> DatasetCaseRead:
        """One case as a version holds it - the newest unless one is named. Needs
        `datasets:view` on the dataset.

        Raises:
            NotFoundError: The dataset is not one the caller may read, or the
                version does not hold the case.
        """
        dataset = await self.get(ctx, dataset_id)
        return (
            await self.case_reads(ctx, [await self.case_at(ctx, dataset, case_id, version=version)])
        )[0]

    async def case_at(
        self, ctx: Principal, dataset: Dataset, case_id: UUID, *, version: int | None = None
    ) -> DatasetCase:
        """The revision of a case a version holds - the newest version unless one is named.

        Raises:
            NotFoundError: When that version does not exist or does not hold the case.
        """
        held = await self._version(ctx, dataset, version)
        found = (
            None
            if held is None
            else await dataset_repo.find_case(
                self.db, held.id, case_id, organization_id=ctx.organization_id
            )
        )
        if found is None:
            raise NotFoundError(
                message="This version of the dataset holds no such case",
                details={"dataset_id": dataset.id, "case_id": case_id, "version": version},
            )
        return found[0]

    async def update_case(
        self, ctx: Principal, dataset_id: UUID, case_id: UUID, data: DatasetCaseUpdate
    ) -> DatasetCaseRead:
        """Edit a case. The edit is a new revision in a new version; the old one stays readable."""
        dataset = await self._locked(ctx, dataset_id)
        previous, current, position = await self._held_case(ctx, dataset, case_id)
        [visible] = await self.case_reads(ctx, [current])
        hidden_fields = data.model_fields_set - {"tags", "order_mode"}
        if visible.masked and hidden_fields:
            raise AuthorizationError(
                message="Access to the protected source is required before its text can be edited",
                details={"permission": "runs:view", "fields": sorted(hidden_fields)},
            )
        merged = {
            **DatasetCaseRead.model_validate(current).model_dump(),
            **writable(data, over=DatasetCase),
        }
        # Each half is valid alone, but an edit clearing the only expectation the
        # stored case had leaves a union that is not.
        try:
            content = EditedCaseContent.model_validate(
                {key: merged[key] for key in DatasetCaseContent.model_fields}
            )
        except ValidationError as exc:
            raise InvalidCaseError(
                message="This edit leaves a case that is not valid",
                details={"fields": field_problems(exc.errors(), root="")},
            ) from None
        content = content.model_copy(
            update={
                "checks": await MonetaryService(self.db).checks(
                    ctx.organization_id,
                    content.checks,
                    previous=StoredCaseContent.model_validate(current).checks,
                )
            }
        )
        fields, redacted = redacted_case(content)
        provenance = {
            "source_run_id": current.source_run_id,
            "source_conversation_id": current.source_conversation_id,
            "source_message_id": current.source_message_id,
            "source_document_id": current.source_document_id,
        }
        revision = self._revision(
            ctx,
            dataset,
            fields,
            source=CaseSource(current.source),
            case_id=current.case_id,
            partition=current.improvement_partition,
            authorship=Authorship(
                asked_by=current.asked_by_user_id,
                history=_realigned(current, fields.get("history") or []),
                noted_by=current.noted_by_user_id,
            ),
            **provenance,
        )
        revision.from_conversation = revision.from_conversation or current.from_conversation
        revision.from_room = current.from_room
        revision.generated_room_ids = current.generated_room_ids
        if data.input is None:
            # Still the placeholder an erasure left, so still not worth asking.
            revision.anonymised_at = current.anonymised_at
        await self._mint(
            ctx,
            dataset,
            change=DatasetChange.EDIT,
            previous=previous,
            replaced=(current, revision, position),
            redacted=redacted,
        )
        return (await self.case_reads(ctx, [revision]))[0]

    async def remove_case(self, ctx: Principal, dataset_id: UUID, case_id: UUID) -> None:
        """Leave a case out of a new version. The versions that held it still do."""
        dataset = await self._locked(ctx, dataset_id)
        previous, current, _ = await self._held_case(ctx, dataset, case_id)
        await self._mint(
            ctx, dataset, change=DatasetChange.REMOVE, previous=previous, removed=current
        )

    async def import_cases(
        self,
        ctx: Principal,
        dataset_id: UUID,
        *,
        content: bytes,
        filename: str | None,
        fmt: DatasetFileFormat | None,
    ) -> DatasetVersionRead:
        """Append every case in a CSV or JSONL file, as one new version.

        The file is parsed and redacted on the bounded file pool, off the event loop, and
        measured against the ceiling before the dataset is locked, so a large
        upload holds up neither the API nor anybody else's edit; and it is refused
        whole if any row is wrong (see :func:`dataset_files.parse`). The ceiling is
        checked again under the lock, against the count it guards.
        """
        current = await self.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        cases = await run_blocking(_read_import, content, dataset_files.format_of(filename, fmt))
        _refuse_past_ceiling(current.case_count, len(cases))
        revisions: list[DatasetCase] = []
        redacted = 0
        monetary = MonetaryService(self.db)
        for fields, found in cases:
            parsed_case = DatasetCaseContent.model_validate(fields)
            normalized = await monetary.checks(
                ctx.organization_id, parsed_case.checks, preserve_terms=True
            )
            fields["checks"] = [check.model_dump(mode="json") for check in normalized]
            redacted += found
            revisions.append(self._revision(ctx, current, fields, source=CaseSource.IMPORT))
        dataset = await self._locked(ctx, dataset_id)
        previous = await self._version(ctx, dataset, None)
        version = await self._mint(
            ctx,
            dataset,
            change=DatasetChange.IMPORT,
            previous=previous,
            added=revisions,
            redacted=redacted,
        )
        return _version_read(version)

    async def export(
        self,
        ctx: Principal,
        dataset_id: UUID,
        *,
        version: int | None,
        fmt: DatasetFileFormat,
    ) -> ExportResult:
        """One version's cases as a file with source privacy applied.

        Audited like every bulk export: a dataset's cases are often copied from
        real conversations, and who took a copy of them away is worth recording.
        """
        dataset = await self.get(ctx, dataset_id)
        held = await self._version(ctx, dataset, version)
        cases = (
            await dataset_repo.list_cases(
                self.db, held.id, organization_id=ctx.organization_id, limit=None
            )
            if held is not None
            else []
        )
        content = dataset_files.render(await self.case_reads(ctx, cases), fmt)
        number = held.number if held is not None else 0
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action="dataset.exported",
            target_type="dataset",
            target_id=str(dataset.id),
            details={"version": number, "format": fmt, "row_count": len(cases)},
        )
        return ExportResult(
            content=content,
            filename=stamp(f"dataset_v{number}", datetime.now(UTC), fmt),
            row_count=len(cases),
        )

    async def add_from_message(
        self, ctx: Principal, dataset_id: UUID, data: DatasetCaseFromMessage
    ) -> DatasetCaseRead:
        """Turn an agent's answer into a case: the question, the turns before it, the answer.

        `with_history` false leaves the turns before the question out, for a
        question that stands on its own in a conversation that was about more.

        The answer is the agent's whole reply to the question - every step it
        wrote before the next question, whichever of them `message_id` names.
        Its text becomes the counter-example (or the reference answer, when
        somebody is keeping a good one), and a good one's tool calls become the
        calls the case expects, by tool name - those that succeeded and that
        change something, so a mistaken call and a read are not asked for again. The newest comment left with a
        thumbs-down on the reply becomes the note, and the case keeps a link to
        the run, the conversation and the reply's last step.

        The source is checked like any read of a transcript: it must be in the
        caller's organization, and the caller must hold `runs:view` (which reads
        every run in it, as Activity does) or be able to open the conversation.
        Copying an answer from a room always requires membership in the room.

        Raises:
            NotFoundError: For a message that is not there, is in another
                organization, or is in a conversation the caller may not read.
            BadRequestError: For a message that is not an agent's answer, one
                with nothing to keep - no text, nor for a reference a tool call -
                or one with no question before it.
            AlreadyExistsError: The dataset's newest version already holds a
                case made from this answer.
        """
        dataset = await self.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        content, provenance, authorship = await self._case_from_message(
            ctx, dataset, data.message_id, data.answer_as, with_history=data.with_history
        )
        return await self._add(
            ctx,
            dataset_id,
            content,
            source=CaseSource.CONVERSATION,
            authorship=authorship,
            **provenance,
        )

    async def _case_from_message(
        self,
        ctx: Principal,
        dataset: Dataset,
        message_id: UUID,
        answer_as: AnswerAs,
        *,
        with_history: bool = True,
    ) -> tuple[DatasetCaseContent, dict[str, UUID | None], Authorship]:
        """The case an agent's answer makes, and the links back to where it came from.

        Raises as :meth:`add_from_message` documents.
        """
        missing = NotFoundError(message="Message not found", details={"message_id": message_id})
        message = await conversation_repo.get_message_by_id(self.db, message_id)
        if message is None:
            raise missing
        conversation = await self._case_conversation(
            ctx, message, reads_runs=PrincipalService.scope_for(ctx, Perm.RUNS_VIEW) >= Scope.ALL
        )
        if conversation is None:
            raise missing
        if message.role != "assistant":
            raise refused_field("message_id", "Only an agent's answer can be added to a dataset")
        if conversation.kind == "room":
            if message.run_id is None:
                raise refused_field("message_id", "This room answer has no recorded run")
            before, reply = await room_repo.case_messages(
                self.db,
                room_id=conversation.id,
                run_id=message.run_id,
                root_id=message.reply_to_message_id,
                history_limit=MAX_HISTORY_TURNS if with_history else 0,
                reply_limit=_MAX_REPLY_STEPS,
            )
            if not any(step.id == message.id for step in reply):
                raise refused_field("message_id", "The matching room question or answer is missing")
            asking = len(before)
        else:
            before = await conversation_repo.get_messages_before(
                self.db,
                conversation.id,
                organization_id=ctx.organization_id,
                ordinal=message.ordinal,
                limit=MAX_HISTORY_TURNS + _MAX_REPLY_STEPS + 1,
            )
            after = await conversation_repo.get_messages_following(
                self.db,
                conversation.id,
                organization_id=ctx.organization_id,
                ordinal=message.ordinal,
                limit=_MAX_REPLY_STEPS,
            )
            asking = len(before)
            while asking > 0 and before[asking - 1].role == "assistant":
                asking -= 1
            reply = [
                *before[asking:],
                message,
                *takewhile(lambda turn: turn.role == "assistant", after),
            ]
        last = reply[-1]
        answer = "\n\n".join(turn.content.strip() for turn in reply if turn.content.strip())
        keeps_good = answer_as == "reference_answer"
        calls = (
            await self._expected_calls(ctx, last.run_id or message.run_id, reply)
            if keeps_good
            else []
        )
        if not answer and not calls:
            raise refused_field(
                "message_id",
                "This answer has no text, nor a tool call that changed something, to keep as a case"
                if keeps_good
                else "This answer has no text to keep as a counter-example; keep it as a "
                "reference answer to expect the tools it called",
            )
        newest = await self._version(ctx, dataset, None)
        if newest is not None:
            await self._refuse_held_answer(ctx, newest, last.id)

        earlier = [
            turn
            for turn in before[:asking]
            if turn.role in ("user", "assistant") and turn.content.strip()
        ]
        asked = next(
            (index for index in range(len(earlier) - 1, -1, -1) if earlier[index].role == "user"),
            None,
        )
        if asked is None:
            raise refused_field("message_id", "This answer has no question before it to test on")
        notes = await message_rating_repo.get_down_rating_notes_for_messages(
            self.db, message_ids=[turn.id for turn in reply], organization_id=ctx.organization_id
        )
        noted = next((notes[turn.id] for turn in reversed(reply) if turn.id in notes), None)
        if noted is None:
            # What came of the answer later says what was wrong with it, when
            # nobody said so on the answer itself.
            outcomes = await run_outcome_repo.bad_notes_for_runs(
                self.db,
                list({turn.run_id for turn in reply if turn.run_id is not None}),
                organization_id=ctx.organization_id,
            )
            noted = next(
                (
                    outcomes[run]
                    for turn in reversed(reply)
                    if (run := turn.run_id) is not None and run in outcomes
                ),
                None,
            )
        shown = earlier[:asked][-MAX_HISTORY_TURNS:] if with_history else []
        speakers = await self._speakers(
            [*shown, earlier[asked]],
            owner=conversation.user_id,
            in_project=conversation.project_id is not None,
        )
        try:
            content = DatasetCaseContent(
                input=earlier[asked].content,
                history=[{"role": turn.role, "content": turn.content} for turn in shown],
                counter_example=None if keeps_good else answer,
                reference_answer=(answer or None) if keeps_good else None,
                expected_tool_calls=[
                    ExpectedToolCall(tool=name) for name in calls[:_MAX_EXPECTED_CALLS]
                ],
                note=None if noted is None else noted[0],
            )
        except ValidationError as exc:
            raise BadRequestError(
                message="This conversation is too long to keep as a case",
                details={"fields": field_problems(exc.errors(), root="message_id")},
            ) from None
        return (
            content,
            {
                "source_run_id": last.run_id or message.run_id,
                "source_conversation_id": conversation.id,
                "source_message_id": last.id,
            },
            Authorship(
                asked_by=speakers.get(earlier[asked].id),
                history=tuple(speakers.get(turn.id) for turn in shown),
                noted_by=None if noted is None else noted[1],
            ),
        )

    async def _speakers(
        self, turns: list[Message], *, owner: UUID | None, in_project: bool
    ) -> dict[UUID, UUID | None]:
        """Who typed each person's turn: its signed-in author, the account its chat identity
        is linked to, or - for a console thread outside a project, from before authors were
        kept - the thread's owner. Nobody for an agent's turn."""
        linked = await personal_data_repo.linked_people(
            self.db, [turn.channel_identity_id for turn in turns if turn.channel_identity_id]
        )
        speakers: dict[UUID, UUID | None] = {}
        for turn in turns:
            if turn.role != "user":
                speakers[turn.id] = None
            elif turn.author_user_id is not None:
                speakers[turn.id] = turn.author_user_id
            elif turn.channel_identity_id is not None:
                speakers[turn.id] = linked.get(turn.channel_identity_id)
            else:
                speakers[turn.id] = None if in_project else owner
        return speakers

    async def _refuse_held_answer(
        self, ctx: Principal, version: DatasetVersion, message_id: UUID
    ) -> None:
        kept = await dataset_repo.case_from_message(
            self.db, version.id, message_id, organization_id=ctx.organization_id
        )
        if kept is not None:
            raise AlreadyExistsError(
                message="This answer is already a case of this dataset",
                details={"case_id": kept.case_id},
            )

    async def add_from_messages(
        self,
        ctx: Principal,
        dataset_id: UUID,
        message_ids: list[UUID],
        *,
        answer_as: AnswerAs | Mapping[UUID, AnswerAs] = "counter_example",
        with_history: bool = True,
        limit: int | None = None,
        one_per_question: bool = False,
    ) -> tuple[DatasetVersionRead | None, int]:
        """Add several agents' answers as cases, in one new version.

        `answer_as` is one for every answer, or each answer's own by its id - a
        good answer kept as the reference beside a bad one kept as the
        counter-example, still in one version; an id it does not name is kept
        as a counter-example. `with_history` false leaves out the turns before
        each question. `limit` stops once that many cases are built, so answers
        the caller may not read never take a place; the ones not reached are
        neither added nor counted as skipped. `one_per_question` keeps only the
        first answer given to each question, compared without case or spacing, so
        a question never holds both an answer to give and one to avoid.

        Each answer is built and checked as :meth:`add_from_message` builds and
        checks one. An answer the caller may not read - absent, in another
        organization or in a conversation they cannot open, all counted alike -
        or one with no question before it, is skipped rather than refusing the
        rest, as is a reply the dataset already holds or the batch named twice. Measured against the ceiling and redacted before the dataset is
        locked, as :meth:`import_cases` is.

        Returns:
            The version the cases were added in - `None` when none could be -
            and how many answers were skipped.

        Raises:
            NotFoundError: For a dataset the caller may not edit.
            BadRequestError: When the cases would take the dataset past
                :data:`MAX_CASES`.
        """
        current = await self.get(ctx, dataset_id, perm=Perm.DATASETS_EDIT)
        built: list[tuple[DatasetCaseContent, dict[str, UUID | None], Authorship]] = []
        replies: set[UUID | None] = set()
        questions: set[str] = set()
        examined = 0
        for message_id in message_ids:
            if limit is not None and len(built) >= limit:
                break
            examined += 1
            kept_as = (
                answer_as.get(message_id, "counter_example")
                if isinstance(answer_as, Mapping)
                else answer_as
            )
            try:
                case = await self._case_from_message(
                    ctx, current, message_id, kept_as, with_history=with_history
                )
            except NotFoundError, BadRequestError, AlreadyExistsError:
                continue
            if case[1]["source_message_id"] in replies:
                continue
            question = " ".join(case[0].input.split()).casefold()
            if one_per_question and question in questions:
                continue
            replies.add(case[1]["source_message_id"])
            questions.add(question)
            built.append(case)
        skipped = examined - len(built)
        if not built:
            return None, skipped
        _refuse_past_ceiling(current.case_count, len(built))
        redacted_revisions: list[tuple[DatasetCase, int]] = []
        for content, provenance, authorship in built:
            fields, found = redacted_case(content)
            redacted_revisions.append(
                (
                    self._revision(
                        ctx,
                        current,
                        fields,
                        source=CaseSource.CONVERSATION,
                        authorship=authorship,
                        partition=None,
                        **provenance,
                    ),
                    found,
                )
            )
        dataset = await self._locked(ctx, dataset_id)
        previous = await self._version(ctx, dataset, None)
        # A request that added one of these answers since the check above held
        # this lock first; its case stands and the twin is skipped.
        held = (
            set()
            if previous is None
            else await dataset_repo.messages_held(
                self.db,
                previous.id,
                [
                    case.source_message_id
                    for case, _ in redacted_revisions
                    if case.source_message_id
                ],
                organization_id=ctx.organization_id,
            )
        )
        revisions = [case for case, _ in redacted_revisions if case.source_message_id not in held]
        redacted = sum(
            found for case, found in redacted_revisions if case.source_message_id not in held
        )
        skipped += len(redacted_revisions) - len(revisions)
        if not revisions:
            return None, skipped
        version = await self._mint(
            ctx,
            dataset,
            change=DatasetChange.ADD,
            previous=previous,
            added=revisions,
            redacted=redacted,
        )
        return _version_read(version), skipped

    async def _expected_calls(
        self, ctx: Principal, run_id: UUID | None, reply: list[Message]
    ) -> list[str]:
        """The tools a good reply called that a case should expect: those that succeeded
        and that the answering agent's spec does not declare read-only.

        A code-mode script stands for the calls it made, as it does when the case is
        graded (`scored_calls`). A script whose run did not keep every call drafts no
        expectation: the calls left out may be the ones a case should expect."""
        calls = await conversation_repo.tool_calls_of_messages(self.db, [turn.id for turn in reply])
        reads: set[str] = set()
        run = (
            None
            if run_id is None
            else await agent_run_repo.get_run(self.db, run_id, organization_id=ctx.organization_id)
        )
        if run is not None and run.agent_version_id is not None:
            version = await agent_repo.get_version(
                self.db, run.agent_version_id, organization_id=ctx.organization_id
            )
            if version is not None:
                tools = capability_tools(AgentSpec.model_validate(version.spec))
                reads = {name for name, tool in tools.items() if tool.read_only}
        if not every_call_kept(calls):
            return []
        succeeded: list[str] = []
        for call in calls:
            script = [] if call.script_calls is None else call.script_calls["calls"]
            if script:
                succeeded.extend(
                    entry["tool_name"] for entry in script if entry["outcome"] == "success"
                )
            elif call.status == "completed":
                succeeded.append(call.tool_name)
        return [name for name in succeeded if name not in reads]
