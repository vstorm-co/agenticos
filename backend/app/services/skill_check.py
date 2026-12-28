"""Checking a skill change on every agent of the line it would change.

A skill is shared, so a change is judged on every agent that would read it: on
main, the agents following main's newest version; on a fork, the fork's agents.
Agents pinned to an older version, and the agents of other lines, are not run -
the change does not reach them.

**What runs.** Each agent's published version answers twice per question, with
the line's newest text and with the candidate, through the ordinary paired eval
run with the candidate served in place of the stored text. First the skill's
own test questions, the same set on every agent; then the agent's own: in a
`quick` check at most four of its dataset's questions on which its newest answer
loaded the skill, in a `thorough` one its whole dataset. A change to the
description is always thorough, because the description decides when every
agent opens the skill at all.

**Who pays and who may.** Each agent's share is its own eval runs, billed to that
agent like any other. Starting needs `runs:view` and edit access to the skill.
An agent the person may not run is not run: it stays `unknown`, named if they
may see it and counted if not, and they acknowledge it before applying. There is
no path by which a check runs an agent its starter could not.

**Deciding.** `skill_check_rules` reads the result. A person then applies the
change - pinning first, in the same transaction, the agents it made worse to the
version they read now - makes it a fork for the agents they pick, or discards it.
"""

import hashlib
import json
import logging
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from pydantic import JsonValue, TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.skills import SkillBody, SkillBodyFile
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AppException,
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, Perm
from app.core.skill_files import ResourceEncoding
from app.db.locks import LockScope, hold_subject
from app.db.models.agent import Agent
from app.db.models.dataset import Dataset, DatasetCase
from app.db.models.eval_run import EvalRunPurpose, EvalRunStatus
from app.db.models.skill import Skill
from app.db.models.skill_check import (
    SKILL_CHECK_VERDICT_VERSION,
    AgentState,
    CheckMode,
    CheckOutcome,
    CheckSource,
    CheckStatus,
    CheckVerdict,
    SampleKind,
    SearchSource,
    SkillCheck,
    SkillCheckAgent,
    UnknownReason,
)
from app.db.models.skill_proposal import ProposalStatus, SkillProposal
from app.db.models.skill_version import SkillFork, SkillVersion, SkillVersionSource
from app.repositories import (
    agent_repo,
    conversation_repo,
    dataset_repo,
    eval_run_repo,
    improvement_repo,
    skill_check_repo,
    skill_improvement_repo,
    skill_proposal_repo,
    skill_repo,
    skill_version_repo,
)
from app.schemas.dataset import AnswerAs, DatasetCreate, DatasetRead
from app.schemas.eval_run import EvalComparisonRead, EvalRunRequest, ProposalCheckRecord
from app.schemas.improvement import VerdictCriterion, VerdictFamily
from app.schemas.resource_usage import ProposalDecision
from app.schemas.skill_check import (
    AgentRef,
    CandidateText,
    CheckStage,
    LineRef,
    RejudgedChecks,
    SkillCheckAgentRead,
    SkillCheckApplied,
    SkillCheckApply,
    SkillCheckAwaiting,
    SkillCheckEstimate,
    SkillCheckFork,
    SkillCheckForked,
    SkillCheckList,
    SkillCheckRead,
    SkillCheckStart,
    SkillTestSetStart,
    SkillUpdateCheck,
    StageCounts,
    StageKind,
)
from app.schemas.skill_version import (
    SkillBindingChange,
    SkillForkCreate,
    SkillVersionCreate,
    VersionRef,
)
from app.services import skill_check_rules as rules
from app.services.access import AGENT, DATASET, SKILL, accessible_ids
from app.services.authz import PrincipalService
from app.services.background_jobs import enqueue
from app.services.criterion_access import readable_criterion_skill_ids
from app.services.dataset import DatasetService
from app.services.eval_comparison import CriterionMove
from app.services.eval_run import EvalRunService, family_move
from app.services.improvement_data import MIN_HOLDOUT_CASES, input_hash
from app.services.improvement_states import criterion_details, family_details
from app.services.notifications import NotificationService
from app.services.room import hidden_room_sources
from app.services.scoring import ScoringService
from app.services.skill_agents import LineAgent, SkillAgentService
from app.services.skill_proposal import PROPOSAL_QUOTES_CREDENTIAL, proposal_quotes_credential
from app.services.skill_search_access import may_read_text
from app.services.skill_versions import SkillVersionService, manifest_of

logger = logging.getLogger(__name__)

STALE_AFTER = timedelta(hours=24)
"""How long a check may run before the sweep ends it: an eval run is minutes, a day is lost."""

TEST_SET_FROM_EVIDENCE = 12
"""How many recent answers a skill's first test questions are made from."""

_SETTLED_RUNS = (
    EvalRunStatus.COMPLETED,
    EvalRunStatus.CANCELLED,
    EvalRunStatus.FAILED,
    EvalRunStatus.BUDGET_EXCEEDED,
)
_AWAITING_LIMIT = 20
"""How many open checks "Waiting for you" lists; it shows the newest few."""


@dataclass(frozen=True)
class Candidate:
    """The text a check measures, and what it was written against."""

    description: str
    content: str
    resources: tuple[SkillBodyFile, ...] | None = None
    replaces: bool = False
    """`resources` is the whole set of files, so the line's others are dropped."""
    described: bool = False
    manifest_metadata: dict[str, JsonValue] | None = None
    """`resources` carry their own descriptions, as a merge's files do; otherwise a
    replaced file keeps the line's."""

    def body(self, fork_id: UUID | None = None, *, over_pin: bool = False) -> SkillBody:
        return SkillBody(
            description=self.description,
            content=self.content,
            resources=self.resources,
            manifest_metadata=self.manifest_metadata,
            fork_id=fork_id,
            over_pin=over_pin,
        )

    def digest(self) -> str:
        document: dict[str, JsonValue] = {
            "description": self.description,
            "content": self.content,
            "resources": None
            if self.resources is None
            else [
                [
                    item.name,
                    item.description,
                    item.content,
                    *([item.encoding] if item.encoding != "utf8" else []),
                ]
                for item in self.resources
            ],
        }
        if self.manifest_metadata:
            document["manifest_metadata"] = self.manifest_metadata
        return hashlib.sha256(
            json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()


@dataclass(frozen=True)
class Stage:
    kind: StageKind
    dataset: Dataset
    case_ids: list[UUID] | None = None
    version: int | None = None
    """The dataset version asked; `None` asks its latest."""
    asked: int | None = None
    """How many questions it asks, once the ones it leaves out are known."""


@dataclass
class Planned:
    """One agent of the line as the check would run it."""

    agent: Agent
    agent_version: int
    via_specialist: str | None
    stages: list[Stage] = field(default_factory=list)
    sample: SampleKind | None = None
    unknown: UnknownReason | None = None
    expected: Decimal = Decimal(0)
    at_most: Decimal = Decimal(0)


@dataclass(frozen=True)
class Learned:
    """What a change learned from beyond its conversations: runs, and the hashed inputs of
    questions from other datasets. A question from either is not measured."""

    run_ids: set[UUID] = field(default_factory=set)
    input_hashes: set[str] = field(default_factory=set)

    def taught(self, case: DatasetCase) -> bool:
        return case.source_run_id in self.run_ids or input_hash(case.input) in self.input_hashes


@dataclass(frozen=True)
class Plan:
    skill: Skill
    fork: SkillFork | None
    base: SkillVersion
    candidate: Candidate
    mode: CheckMode
    description_changed: bool
    agents: list[Planned]
    org_remaining: Decimal | None
    proposal: SkillProposal | None
    candidate_hash: str
    served: tuple[SkillBodyFile, ...]
    excluded: tuple[UUID, ...] = ()
    evidence_run_ids: tuple[UUID, ...] = ()
    evidence_input_hashes: tuple[str, ...] = ()
    skill_set_case_ids: list[UUID] | None = None
    agent_id: UUID | None = None
    candidate_version_id: UUID | None = None


def _proposal_candidate(proposal: SkillProposal) -> Candidate:
    from app.services.skill_proposal import replaces_files

    replaces = replaces_files(proposal)
    files = (
        tuple(
            SkillBodyFile(name=name, description=None, content=text)
            for name, text in sorted(proposal.resources.items())
        )
        if proposal.resources or replaces
        else None
    )
    return Candidate(proposal.description, proposal.content, files, replaces=replaces)


def _proposal_digest(proposal: SkillProposal) -> str:
    """The digest a check of this proposal records, so a later decision can tell it apart."""
    return _proposal_candidate(proposal).digest()


class SkillCheckService:
    """Plan, run, read and decide checks of a skill change."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.versions = SkillVersionService(db)
        self.agents = SkillAgentService(db)
        self.evals = EvalRunService(db)
        self.datasets = DatasetService(db)

    async def _line(
        self, ctx: AuthContext, skill: Skill, fork_id: UUID | None
    ) -> tuple[SkillFork | None, SkillVersion]:
        fork = None
        if fork_id is not None:
            fork = await skill_version_repo.get_fork(
                self.db, fork_id, organization_id=ctx.organization_id, skill_id=skill.id
            )
            if fork is None:
                raise refused_field("fork_id", "This skill has no such fork")
            SkillVersionService.refuse_archived(fork)
        latest = SkillVersionService.line_latest(skill, fork)
        assert latest is not None, "every line serves a version"
        base = await skill_version_repo.get_version(
            self.db, latest, organization_id=ctx.organization_id, skill_id=skill.id
        )
        assert base is not None, "a line's newest version exists"
        return fork, base

    async def _candidate(
        self, ctx: AuthContext, skill: Skill, data: SkillCheckStart
    ) -> tuple[Candidate, SkillProposal | None, UUID | None]:
        """The text to check, the proposal it is, and the fork that proposal is for."""
        if data.candidate is not None:
            return _from_text(data.candidate), None, data.fork_id
        assert data.proposal_id is not None, "a start names a text or a proposal"
        proposal = await skill_proposal_repo.get(
            self.db, data.proposal_id, organization_id=ctx.organization_id
        )
        if (
            proposal is None
            or proposal.skill_id != skill.id
            or proposal.status != ProposalStatus.PENDING.value
            or await hidden_room_sources(self.db, ctx, proposal.source_room_ids)
        ):
            raise NotFoundError(
                message="No change to this skill is waiting", details={"skill_id": skill.id}
            )
        if proposal.fork_id != data.fork_id:
            raise refused_field("fork_id", "The proposal is for another line of this skill")
        if proposal_quotes_credential(proposal):
            raise BadRequestError(
                message=PROPOSAL_QUOTES_CREDENTIAL, details={"proposal_id": proposal.id}
            )
        from app.services.skill_proposal import PROPOSAL_HIDES_TEXT, proposal_hides_text

        if proposal_hides_text(proposal):
            raise BadRequestError(
                message=PROPOSAL_HIDES_TEXT,
                details={"proposal_id": proposal.id, "reason": "hidden_characters"},
            )
        return _proposal_candidate(proposal), proposal, proposal.fork_id

    async def _served(self, candidate: Candidate, base: SkillVersion) -> tuple[SkillBodyFile, ...]:
        """The files a candidate is served with: the line's, with its own replacing or added.

        The same files applying it writes, so the check measures what would ship.
        """
        files = {
            name: SkillBodyFile(
                name=name,
                description=entry["description"],
                content="",
                encoding=entry.get("encoding", "utf8"),
            )
            for name, entry in base.resources.items()
        }
        for name, content in (await self.versions.files_of(base)).items():
            files[name] = SkillBodyFile(
                name=name,
                description=files[name].description,
                content=content,
                encoding=files[name].encoding,
            )
        # A replaced file keeps its description, on main (`put_resources`) and on a fork
        # (`_apply_to_fork`) alike; only a merge's files bring their own.
        for item in candidate.resources or ():
            kept = files[item.name].description if item.name in files else None
            files[item.name] = SkillBodyFile(
                name=item.name,
                description=item.description if candidate.described else kept,
                content=item.content,
                encoding=item.encoding,
            )
        names = {item.name for item in candidate.resources or ()} if candidate.replaces else files
        return tuple(files[name] for name in sorted(names))

    async def _held_out(
        self,
        ctx: AuthContext,
        test_set: Dataset | None,
        holdout: Mapping[UUID, Collection[UUID]],
    ) -> int:
        """How many of the skill's questions a check compares: its held-out ones, or those
        a session keeps aside."""
        if test_set is None or not test_set.case_count:
            return 0
        kept = _kept(test_set, holdout)
        if kept is not None:
            return len(kept)
        stats = await dataset_repo.case_stats_at(
            self.db, {test_set.id: test_set.latest_version}, organization_id=ctx.organization_id
        )
        return stats[test_set.id].holdout_cases if test_set.id in stats else 0

    async def _test_set(self, ctx: AuthContext, skill: Skill) -> Dataset | None:
        return await dataset_repo.for_skill(self.db, skill.id, organization_id=ctx.organization_id)

    async def _plan(
        self,
        ctx: AuthContext,
        skill_id: UUID,
        data: SkillCheckStart,
        *,
        only: Sequence[UUID] | None = None,
        holdout: Mapping[UUID, Collection[UUID]] | None = None,
        exclude_conversations: Sequence[UUID] = (),
        evidence_run_ids: Sequence[UUID] = (),
        evidence_input_hashes: Sequence[str] = (),
        pinned: UUID | None = None,
        files: tuple[SkillBodyFile, ...] | None = None,
    ) -> Plan:
        """What a check would run, refusing what could not; nothing is written.

        `pinned` checks main's newest version on that one agent, against the version
        it is pinned to, in place of a change to a line; `data` gives only the mode.

        `only` narrows the agents to those named, for a caller checking one pinned
        agent's update rather than a line. `holdout` limits a dataset, by its id, to
        the questions a session keeps aside for measuring; `exclude_conversations`
        leaves out the questions taken from the conversations a change learned from,
        and `evidence_run_ids` and `evidence_input_hashes` those taken from its runs
        and the copies of questions it learned from in other datasets.
        `files` is a text's whole set of files, which replaces the line's: a merge of
        two lines takes its files from either.
        """
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(
                message="Checking a skill change needs runs:view",
                details={"permission": "runs:view"},
            )
        skill = await self.versions.skill_for(ctx, skill_id, Perm.SKILLS_EDIT)
        proposal: SkillProposal | None = None
        fork: SkillFork | None = None
        target: SkillVersion | None = None
        proposal_hash: str | None = None
        if pinned is None:
            candidate, proposal, fork_id = await self._candidate(ctx, skill, data)
            if proposal is not None:
                proposal_hash = _proposal_digest(proposal)
            if files is not None:
                candidate = replace(candidate, resources=files, replaces=True, described=True)
            fork, base = await self._line(ctx, skill, fork_id)
            if data.base_version_id is not None and data.base_version_id != base.id:
                raise ConcurrentChangeError(
                    message=(
                        f"'{skill.name}' changed since you opened it (now v{base.number}). Copy "
                        "your text, open the newest version and check it again."
                    ),
                    details={"version": base.number},
                )
            if proposal is not None and proposal.base_version_id != base.id:
                raise ConcurrentChangeError(
                    message=(
                        f"'{skill.name}' changed since this was proposed. Compare the two and "
                        "edit the skill by hand, or ask again."
                    ),
                    details={"proposal_id": proposal.id, "version": base.number},
                )
            users = _per_agent(
                await self.agents.line_agents(skill, None if fork is None else fork.id)
            )
            if only is not None:
                users = [user for user in users if user.agent.id in set(only)]
            served = await self._served(candidate, base)
        else:
            user, base, target = await self._pinned(ctx, skill, pinned)
            candidate = await self._version_candidate(target)
            users, served = [user], candidate.resources or ()
        if candidate.manifest_metadata is None:
            candidate = replace(candidate, manifest_metadata=base.manifest_metadata or {})
        changed = candidate.description != base.description
        mode = CheckMode.THOROUGH if changed else data.mode
        runnable = await accessible_ids(
            self.db, ctx, [user.agent for user in users], Perm.AGENTS_RUN, resource_type=AGENT
        )
        test_set = await self._test_set(ctx, skill)
        size = rules.sample_size(
            await self._held_out(ctx, test_set, holdout or {}), minimum=MIN_HOLDOUT_CASES
        )
        before = await self.versions.files_of(base)
        changed_words = rules.changed_words(
            "\n".join(
                [
                    base.description,
                    base.content,
                    *(
                        text
                        for name, text in before.items()
                        if base.resources[name].get("encoding", "utf8") == "utf8"
                    ),
                ]
            ),
            "\n".join(
                [
                    candidate.description,
                    candidate.content,
                    *(item.content for item in served or () if item.encoding == "utf8"),
                ]
            ),
        )
        body = {
            skill.id: SkillBody(
                description=candidate.description,
                content=candidate.content,
                resources=served,
                manifest_metadata=candidate.manifest_metadata,
                fork_id=None if fork is None else fork.id,
                over_pin=pinned is not None,
            )
        }
        planned: list[Planned] = []
        org_remaining: Decimal | None = None
        evidence_only: BadRequestError | None = None
        for user in users:
            row = Planned(user.agent, user.agent_version, user.via_specialist)
            planned.append(row)
            if user.agent.id not in runnable:
                row.unknown = UnknownReason.NO_ACCESS
                continue
            row.stages = await self._stages(
                ctx,
                skill,
                user,
                test_set,
                mode,
                changed_words,
                row,
                holdout or {},
                size,
                excluded=exclude_conversations,
                learned=Learned(set(evidence_run_ids), set(evidence_input_hashes)),
            )
            if not row.stages:
                row.unknown = UnknownReason.NO_QUESTIONS
                continue
            remaining: Decimal | None = None
            asked: list[Stage] = []
            skipped: UnknownReason | None = None
            for stage in row.stages:
                try:
                    quote = await self.evals.estimate(
                        ctx,
                        user.agent.id,
                        _request(stage, user.agent_version),
                        purpose=EvalRunPurpose.GATE,
                        candidate_skills=body,
                        exclude_conversations=exclude_conversations,
                        proposal_check=ProposalCheckRecord(
                            kind="skill",
                            base_version=user.agent_version,
                            suggestions=1,
                            evidence_run_ids=list(evidence_run_ids),
                            evidence_input_hashes=list(evidence_input_hashes),
                        ),
                    )
                except AuthorizationError, NotFoundError:
                    row.unknown = UnknownReason.NO_ACCESS
                    break
                except BadRequestError as refused:
                    # Questions nothing can grade, or only ones the change learned from,
                    # measure nothing on this agent; its other stage still may.
                    reason = _skipped(refused)
                    if reason is None:
                        raise
                    if skipped is None and reason is UnknownReason.ALL_EVIDENCE:
                        evidence_only = evidence_only or refused
                    skipped = skipped or reason
                    continue
                asked.append(replace(stage, asked=quote.cases))
                row.expected += quote.expected_usd
                row.at_most += quote.total_usd + quote.rerun_ceiling_usd
                remaining = quote.agent_remaining_usd
                org_remaining = quote.org_remaining_usd
            if row.unknown is not None:
                continue
            row.stages = asked
            if not asked:
                row.unknown, row.sample = skipped, None
                continue
            if row.sample is SampleKind.OWN_QUESTIONS and all(
                stage.kind == "skill_set" for stage in asked
            ):
                row.sample = SampleKind.SKILL_SET_ONLY
            if remaining is not None and row.at_most > remaining:
                row.unknown = UnknownReason.NO_BUDGET
        if (
            exclude_conversations
            and evidence_only is not None
            and all(item.unknown is not None for item in planned)
            and any(item.unknown is UnknownReason.ALL_EVIDENCE for item in planned)
        ):
            # A session's check of nothing but its own evidence measures nothing; the
            # refusal names the dataset the person adds other questions to.
            raise evidence_only
        return Plan(
            skill=skill,
            fork=fork,
            base=base,
            candidate=candidate,
            mode=mode,
            description_changed=changed,
            agents=planned,
            org_remaining=org_remaining,
            proposal=proposal,
            candidate_hash=proposal_hash if proposal_hash is not None else candidate.digest(),
            excluded=tuple(exclude_conversations),
            evidence_run_ids=tuple(evidence_run_ids),
            evidence_input_hashes=tuple(evidence_input_hashes),
            skill_set_case_ids=_kept(test_set, holdout or {}),
            served=served,
            agent_id=pinned,
            candidate_version_id=None if target is None else target.id,
        )

    async def _pinned(
        self, ctx: AuthContext, skill: Skill, agent_id: UUID
    ) -> tuple[LineAgent, SkillVersion, SkillVersion]:
        """The pinned agent as it runs, the version it stays on, and main's newest.

        Raises:
            NotFoundError: The caller may not see the agent.
            BadRequestError: The agent's served version does not stay on a main version.
            AlreadyExistsError: It stays on main's newest version already.
        """
        agent = await self.agents.registry.get(ctx, agent_id)
        found = await self.agents.pinned_agent(skill, agent.id)
        if isinstance(found, str):
            raise BadRequestError(
                message=(
                    f"'{skill.name}' is pinned in the specialist '{found}' of '{agent.name}'. "
                    "Change its version in the agent's Builder."
                ),
                details={"agent_id": agent.id, "skill_id": skill.id, "specialist": found},
            )
        if found is None:
            raise BadRequestError(
                message=f"'{agent.name}' is not pinned to a version of '{skill.name}'",
                details={"agent_id": agent.id, "skill_id": skill.id},
            )
        user, number = found
        pinned = (
            await skill_version_repo.get_by_numbers(
                self.db,
                organization_id=ctx.organization_id,
                skill_id=skill.id,
                fork_id=None,
                numbers={number},
            )
        ).get(number)
        assert pinned is not None, "a published binding names a version the skill has"
        assert skill.latest_version_id is not None, "every skill has a main version"
        if pinned.id == skill.latest_version_id:
            raise AlreadyExistsError(
                message=f"'{agent.name}' reads the newest version of '{skill.name}' already",
                details={"agent_id": agent.id, "version": pinned.number},
            )
        newest = await skill_version_repo.get_version(
            self.db, skill.latest_version_id, organization_id=ctx.organization_id, skill_id=skill.id
        )
        assert newest is not None, "a skill's newest version exists"
        return user, pinned, newest

    async def _version_candidate(self, version: SkillVersion) -> Candidate:
        """A stored version as a check serves it: its text and every one of its files."""
        bodies = await self.versions.files_of(version)
        return Candidate(
            version.description,
            version.content,
            tuple(
                SkillBodyFile(
                    name=name,
                    description=version.resources[name]["description"],
                    content=bodies[name],
                    encoding=version.resources[name].get("encoding", "utf8"),
                )
                for name in sorted(bodies)
            ),
            manifest_metadata=version.manifest_metadata or {},
        )

    async def _stages(
        self,
        ctx: AuthContext,
        skill: Skill,
        user: LineAgent,
        test_set: Dataset | None,
        mode: CheckMode,
        changed_words: set[str],
        row: Planned,
        holdout: Mapping[UUID, Collection[UUID]],
        size: int,
        *,
        excluded: Collection[UUID] = (),
        learned: Learned,
    ) -> list[Stage]:
        """The skill's questions, then the agent's own, as far as each exists.

        The agent's own are the dataset its newest improvement session measures on,
        when that is one of the datasets testing it: a change to a skill it uses is
        checked on the questions its own Improve already uses, and a dataset kept
        back for a final measurement stays unasked. Without such a session, the
        first dataset testing it.
        """
        stages: list[Stage] = []
        kept = _kept(test_set, holdout)
        if test_set is not None and test_set.case_count and kept != []:
            stages.append(Stage("skill_set", test_set, kept, test_set.latest_version or None))
        dataset = await self.own_dataset(ctx, user.agent.id)
        if dataset is None:
            if mode is CheckMode.QUICK:
                row.sample = SampleKind.SKILL_SET_ONLY
            return stages
        if mode is CheckMode.THOROUGH:
            own_kept = _kept(dataset, holdout)
            if own_kept != []:
                stages.append(Stage("dataset", dataset, own_kept, dataset.latest_version or None))
            return stages
        picked = await self._sample(
            ctx,
            skill,
            user.agent.id,
            dataset,
            changed_words,
            holdout.get(dataset.id),
            size=size,
            excluded=excluded,
            learned=learned,
        )
        if picked:
            row.sample = SampleKind.OWN_QUESTIONS
            stages.append(Stage("dataset_sample", dataset, picked, dataset.latest_version or None))
        else:
            row.sample = SampleKind.SKILL_SET_ONLY
        return stages

    async def own_dataset(self, ctx: AuthContext, agent_id: UUID) -> Dataset | None:
        """The dataset a skill check asks an agent's own questions from, among those testing
        it that the caller may read: the one its newest Improve session measures on, else
        the first. A skill's own test set is never one.

        A search on a skill learns from this dataset's training questions, so the questions
        its check compares on - the same dataset's held-out ones - stay unseen.
        """
        own = [
            item
            for item in await dataset_repo.testing_agent(
                self.db, agent_id, organization_id=ctx.organization_id
            )
            if item.case_count and item.skill_id is None
        ]
        readable = await accessible_ids(
            self.db, ctx, own, Perm.DATASETS_VIEW, resource_type=DATASET
        )
        sessions = await improvement_repo.list_for_agent(
            self.db, organization_id=ctx.organization_id, agent_id=agent_id, limit=1
        )
        improving = sessions[0].dataset_id if sessions else None
        return next(
            (item for item in own if item.id in readable and item.id == improving),
            next((item for item in own if item.id in readable), None),
        )

    async def _sample(
        self,
        ctx: AuthContext,
        skill: Skill,
        agent_id: UUID,
        dataset: Dataset,
        changed_words: set[str],
        allowed: Collection[UUID] | None = None,
        *,
        size: int = rules.SAMPLE_SIZE,
        excluded: Collection[UUID] = (),
        learned: Learned | None = None,
    ) -> list[UUID]:
        """Held-out questions whose newest answer loaded the skill, none taken from the
        `excluded` conversations nor `learned` from - the run leaves those out, so a sample
        of them would ask fewer questions than it picked."""
        left_out = set(excluded)
        loaded = await skill_check_repo.loaded_cases(
            self.db,
            organization_id=ctx.organization_id,
            agent_id=agent_id,
            dataset_id=dataset.id,
            skill_id=skill.id,
        )
        if not loaded:
            return []
        version = await dataset_repo.get_version(
            self.db, dataset.id, dataset.latest_version, organization_id=ctx.organization_id
        )
        assert version is not None, "a dataset with cases has its latest version"
        # Only held-out questions are compared, so a sample of training ones would
        # measure nothing: the dataset's stored partition, or a session's own draw.
        texts = {
            case.case_id: case.input
            for case in await dataset_repo.list_cases(
                self.db, version.id, organization_id=ctx.organization_id, limit=None
            )
            if case.anonymised_at is None
            and case.source_conversation_id not in left_out
            and (learned is None or not learned.taught(case))
            and (allowed is not None or case.improvement_partition == "holdout")
        }
        return rules.sample(
            [
                rules.SampleCandidate(item.case_id, texts[item.case_id], item.answered_at)
                for item in loaded
                if item.case_id in texts and (allowed is None or item.case_id in allowed)
            ],
            changed_words,
            size=size,
        )

    async def _estimate(self, ctx: AuthContext, plan: Plan) -> SkillCheckEstimate:
        rows = [
            SkillCheckAgent(
                agent_id=item.agent.id,
                agent_version=item.agent_version,
                via_specialist=item.via_specialist,
                state=AgentState.UNKNOWN.value if item.unknown else AgentState.QUEUED.value,
                unknown_reason=item.unknown.value if item.unknown else None,
                sample=item.sample.value if item.sample else None,
                sample_case_ids=_sampled(item),
                dataset_id=_own_dataset(item),
                dataset_version=_own_dataset_version(item),
                expected_usd=item.expected,
                at_most_usd=item.at_most,
                stages=[],
            )
            for item in plan.agents
        ]
        stages = {item.agent.id: item.stages for item in plan.agents}
        expected, at_most = _priced(plan.agents)
        reads, hidden, hidden_unknown = await self._agent_reads(ctx, rows, stages)
        return SkillCheckEstimate(
            line=_line_ref(plan.fork),
            base_version=VersionRef(
                id=plan.base.id, number=plan.base.number, fork_id=plan.base.fork_id
            ),
            mode=plan.mode,
            description_changed=plan.description_changed,
            agents=reads,
            hidden=hidden,
            hidden_unknown=hidden_unknown,
            expected_usd=expected,
            at_most_usd=at_most,
            org_remaining_usd=plan.org_remaining,
            affordable=plan.org_remaining is None or at_most <= plan.org_remaining,
        )

    async def estimate(
        self,
        ctx: AuthContext,
        skill_id: UUID,
        data: SkillCheckStart,
        *,
        only: Sequence[UUID] | None = None,
        holdout: Mapping[UUID, Collection[UUID]] | None = None,
        exclude_conversations: Sequence[UUID] = (),
        evidence_run_ids: Sequence[UUID] = (),
        evidence_input_hashes: Sequence[str] = (),
        files: tuple[SkillBodyFile, ...] | None = None,
    ) -> SkillCheckEstimate:
        """What a check would run on each agent, and what it would cost, as `start` takes it."""
        plan = await self._plan(
            ctx,
            skill_id,
            data,
            only=only,
            holdout=holdout,
            exclude_conversations=exclude_conversations,
            evidence_run_ids=evidence_run_ids,
            evidence_input_hashes=evidence_input_hashes,
            files=files,
        )
        return await self._estimate(ctx, plan)

    async def estimate_update(
        self, ctx: AuthContext, skill_id: UUID, agent_id: UUID, data: SkillUpdateCheck
    ) -> SkillCheckEstimate:
        """What checking main's newest version on one pinned agent would run and cost."""
        plan = await self._plan(ctx, skill_id, _update_start(data), pinned=agent_id)
        return await self._estimate(ctx, plan)

    async def start_update(
        self, ctx: AuthContext, skill_id: UUID, agent_id: UUID, data: SkillUpdateCheck
    ) -> SkillCheckRead:
        """Check main's newest version on one agent pinned to an older one.

        Its result is accepted by moving the agent to main - see `checked_update` -
        never by changing the skill. Raises as :meth:`start` does, and as `_pinned`.

        Raises:
            ConcurrentChangeError: The check would now cost more than `quoted_usd`,
                or check another version than `base_version_id`.
        """
        plan = await self._plan(ctx, skill_id, _update_start(data), pinned=agent_id)
        _, at_most = _priced(plan.agents)
        if (data.base_version_id is not None and plan.base.id != data.base_version_id) or (
            data.quoted_usd is not None and at_most > data.quoted_usd
        ):
            raise ConcurrentChangeError(
                message="This check now costs more or checks another version than was "
                "quoted; estimate it again",
                details={"at_most_usd": str(at_most), "base_version_id": plan.base.id},
            )
        return await self._start(ctx, skill_id, plan, source=CheckSource.CATCH_UP, narrowed=False)

    async def start(
        self,
        ctx: AuthContext,
        skill_id: UUID,
        data: SkillCheckStart,
        *,
        source: CheckSource | None = None,
        only: Sequence[UUID] | None = None,
        holdout: Mapping[UUID, Collection[UUID]] | None = None,
        exclude_conversations: Sequence[UUID] = (),
        evidence_run_ids: Sequence[UUID] = (),
        evidence_input_hashes: Sequence[str] = (),
        source_room_ids: Sequence[UUID | None] = (),
        search_source: SearchSource | None = None,
        pinned: UUID | None = None,
        files: tuple[SkillBodyFile, ...] | None = None,
    ) -> SkillCheckRead:
        """Write a check and start each agent's first stage.

        `search_source` names the agent and dataset a skill search wrote the text from,
        which a reader of the check must be able to run to read the text.

        A check with nothing to run is finished at once: one of a line nobody reads
        passes, since the change reaches no agent, and one whose every agent could
        not be checked waits for a person to acknowledge them. Started by hand again
        while the same check of the same text still runs, it returns that check.

        Raises:
            AuthorizationError: The caller lacks `runs:view`.
            NotFoundError: The skill, the proposal or the fork is not theirs to change.
            BadRequestError: The organization's remaining budget cannot cover the
                check at its most.
        """
        plan = await self._plan(
            ctx,
            skill_id,
            data,
            only=only,
            holdout=holdout,
            exclude_conversations=exclude_conversations,
            evidence_run_ids=evidence_run_ids,
            evidence_input_hashes=evidence_input_hashes,
            pinned=pinned,
            files=files,
        )
        return await self._start(
            ctx,
            skill_id,
            plan,
            source=source,
            narrowed=only is not None or bool(holdout),
            source_room_ids=source_room_ids,
            search_source=search_source,
        )

    async def _start(
        self,
        ctx: AuthContext,
        skill_id: UUID,
        plan: Plan,
        *,
        source: CheckSource | None,
        narrowed: bool,
        source_room_ids: Sequence[UUID | None] = (),
        search_source: SearchSource | None = None,
    ) -> SkillCheckRead:
        """Write the check `plan` describes and start it; `narrowed` when it checks part
        of what a whole check would."""
        expected, at_most = _priced(plan.agents)
        if plan.org_remaining is not None and at_most > plan.org_remaining:
            raise BadRequestError(
                message="The organization's budget left this month cannot cover this check",
                details={
                    "reason": "budget",
                    "at_most_usd": str(at_most),
                    "remaining_usd": str(plan.org_remaining),
                },
            )
        source = source or (
            CheckSource.PROPOSAL if plan.proposal is not None else CheckSource.MANUAL
        )
        if (
            source in (CheckSource.MANUAL, CheckSource.CATCH_UP)
            and not narrowed
            and not plan.excluded
        ):
            await hold_subject(self.db, LockScope.SKILL_CHECK_STARTS_PER_SKILL, plan.skill.id)
            running = await skill_check_repo.running_like(
                self.db,
                organization_id=ctx.organization_id,
                skill_id=plan.skill.id,
                fork_id=None if plan.fork is None else plan.fork.id,
                agent_id=plan.agent_id,
                base_version_id=plan.base.id,
                candidate_hash=plan.candidate_hash,
                mode=plan.mode.value,
                source=source.value,
            )
            if running is not None:
                return await self.read(ctx, skill_id, running.id)
        if plan.proposal is not None:
            locked = await skill_proposal_repo.lock(
                self.db, plan.proposal.id, organization_id=ctx.organization_id
            )
            if locked is None or locked.status != ProposalStatus.PENDING.value:
                raise NotFoundError(message="No change to this skill is waiting")
            if _proposal_digest(locked) != plan.candidate_hash:
                raise ConcurrentChangeError(
                    message="The proposal changed while its check was being planned. Check the current proposal again."
                )
            for open_check in await skill_check_repo.open_for_proposal(
                self.db, plan.proposal.id, organization_id=ctx.organization_id
            ):
                # A finished check the line has moved past can no longer be decided, so
                # it does not stand in the way of checking the change again.
                if open_check.candidate_hash == plan.candidate_hash and (
                    open_check.status == CheckStatus.RUNNING.value
                    or await self._drift(ctx, plan.skill, open_check) is None
                ):
                    raise AlreadyExistsError(
                        message="This change is checked already",
                        details={"check_id": open_check.id},
                    )
        check = await skill_check_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            check=SkillCheck(
                source_room_ids=(list(source_room_ids) or None)
                if plan.proposal is None
                else plan.proposal.source_room_ids,
                skill_id=plan.skill.id,
                fork_id=None if plan.fork is None else plan.fork.id,
                base_version_id=plan.base.id,
                agent_id=plan.agent_id,
                candidate_version_id=plan.candidate_version_id,
                candidate_description=plan.candidate.description,
                candidate_content=plan.candidate.content,
                candidate_resources=_resources_json(plan.served),
                candidate_manifest_metadata=plan.candidate.manifest_metadata,
                candidate_hash=plan.candidate_hash,
                description_changed=plan.description_changed,
                mode=plan.mode.value,
                source=source.value,
                proposal_id=None if plan.proposal is None else plan.proposal.id,
                excluded_conversation_ids=list(plan.excluded),
                evidence_run_ids=list(plan.evidence_run_ids),
                evidence_input_hashes=list(plan.evidence_input_hashes),
                search_source=search_source,
                skill_set_case_ids=plan.skill_set_case_ids,
                status=CheckStatus.RUNNING.value,
                expected_usd=expected,
                at_most_usd=at_most,
                created_by_user_id=ctx.user_id,
                created_by_api_key_id=ctx.api_key_id,
            ),
        )
        rows: list[SkillCheckAgent] = []
        for item in plan.agents:
            row = SkillCheckAgent(
                check_id=check.id,
                agent_id=item.agent.id,
                agent_version=item.agent_version,
                via_specialist=item.via_specialist,
                state=AgentState.UNKNOWN.value if item.unknown else AgentState.RUNNING.value,
                unknown_reason=item.unknown.value if item.unknown else None,
                sample=item.sample.value if item.sample else None,
                sample_case_ids=_sampled(item),
                dataset_id=_own_dataset(item),
                dataset_version=_own_dataset_version(item),
                fixed=0,
                broken=0,
                held_out=0,
                fixed_confirmed=0,
                regressions_confirmed=0,
                noisy=False,
                expected_usd=item.expected,
                at_most_usd=item.at_most,
                stages=[],
            )
            rows.append(row)
        await skill_check_repo.add_agents(self.db, organization_id=ctx.organization_id, rows=rows)
        for item, row in zip(plan.agents, rows, strict=True):
            if item.unknown is None:
                await self._run_stage(ctx, check, row, item.stages[0])
        await self._settle(check, no_readers=not rows)
        return await self.read(ctx, skill_id, check.id)

    async def _stage_body(self, check: SkillCheck) -> SkillBody:
        """Freeze legacy missing file snapshots against their immutable recorded base.

        Candidate hashes identify the submitted change, not this served-file snapshot;
        resuming an older check must not rewrite its fingerprint or use newer live files.
        """
        candidate = _candidate_of(check)
        if candidate.resources is None:
            base = await skill_version_repo.get_version(
                self.db,
                check.base_version_id,
                organization_id=check.organization_id,
                skill_id=check.skill_id,
            )
            if base is None:
                raise NotFoundError(message="The skill check's immutable base is unavailable")
            candidate = replace(candidate, resources=await self._served(candidate, base))
        return candidate.body(check.fork_id, over_pin=check.agent_id is not None)

    async def _run_stage(
        self, ctx: AuthContext, check: SkillCheck, row: SkillCheckAgent, stage: Stage
    ) -> None:
        """Start one stage of one agent; an agent whose run cannot start is unknown.

        The stage's run is held to what is left of the agent's accepted most once
        its earlier stage's run is paid for.
        """
        assert row.agent_version is not None, "only a published agent is run"
        spent = (
            Decimal(0)
            if row.skill_set_run_id is None
            else (
                await eval_run_repo.spending(
                    self.db, row.skill_set_run_id, organization_id=ctx.organization_id
                )
            ).spent_usd
        )
        try:
            body = await self._stage_body(check)
            run = await self.evals.start(
                ctx,
                row.agent_id,
                _request(stage, row.agent_version),
                purpose=EvalRunPurpose.GATE,
                candidate_skills={check.skill_id: body},
                exclude_conversations=check.excluded_conversation_ids,
                proposal_check=ProposalCheckRecord(
                    source_room_ids=check.source_room_ids or [],
                    kind="skill",
                    base_version=row.agent_version,
                    suggestions=1,
                    skill_check_id=check.id,
                    evidence_run_ids=check.evidence_run_ids,
                    evidence_input_hashes=check.evidence_input_hashes,
                ),
                hold_usd=max(row.at_most_usd - spent, Decimal(0)),
            )
        except AppException as refused:
            logger.info(
                "skill_check_stage_refused",
                extra={"check_id": str(check.id), "agent_id": str(row.agent_id)},
            )
            reason = (
                UnknownReason.NO_BUDGET
                if refused.status_code == 402
                else UnknownReason.NO_ACCESS
                if isinstance(refused, (AuthorizationError, NotFoundError))
                else (isinstance(refused, BadRequestError) and _skipped(refused))
                or UnknownReason.FAILED
            )
            await self._end_unjudged(ctx, check, row, reason)
            return
        column = "skill_set_run_id" if stage.kind == "skill_set" else "dataset_run_id"
        await skill_check_repo.update_agent(
            self.db, row=row, values={column: run.id, "state": AgentState.RUNNING.value}
        )

    async def advance(self, check_id: UUID, organization_id: UUID) -> None:
        """Move each agent on once its current stage's run has settled; finish when all have.

        Runs in the worker, as the person who started the check: a check whose
        starter may no longer act stops with its unfinished agents unknown.
        """
        check = await skill_check_repo.get(
            self.db, check_id, organization_id=organization_id, lock=True
        )
        if check is None or check.status != CheckStatus.RUNNING.value:
            return
        try:
            ctx = await PrincipalService(self.db).for_job(
                organization_id=organization_id,
                user_id=check.created_by_user_id,
                api_key_id=check.created_by_api_key_id,
            )
        except AuthenticationError:
            # Started with a key revoked or expired since: no further stage runs on it.
            ctx = None
        if check.created_at < datetime.now(UTC) - STALE_AFTER:
            await self._expire(check, ctx)
            return
        rows = await skill_check_repo.list_agents(
            self.db, [check.id], organization_id=organization_id
        )
        running = [row for row in rows if row.state == AgentState.RUNNING.value]
        if ctx is None:
            # Nobody may carry the check on, so its runs stop spending too.
            await self._end_runs(check, running, now=datetime.now(UTC))
        for row in running:
            if ctx is None:
                await self._unknown(row, UnknownReason.FAILED)
                continue
            await self._advance_agent(ctx, check, row)
        await self._settle(check)

    async def _advance_agent(
        self, ctx: AuthContext, check: SkillCheck, row: SkillCheckAgent
    ) -> None:
        if row.dataset_version is not None and row.dataset_id is None:
            # The agent's own dataset was deleted: only a regression the skill's
            # questions already confirmed is a verdict for the check that was planned.
            await self._end_unjudged(ctx, check, row, UnknownReason.FAILED)
            return
        current = row.dataset_run_id or row.skill_set_run_id
        run = (
            None
            if current is None
            else await eval_run_repo.get(self.db, current, organization_id=ctx.organization_id)
        )
        if current is None or run is None:
            # Deleting a dataset deletes its eval runs, so the stage has nothing to show.
            await self._end_unjudged(ctx, check, row, UnknownReason.FAILED)
            return
        if EvalRunStatus(run.status) not in _SETTLED_RUNS:
            return
        if run.status != EvalRunStatus.COMPLETED.value:
            await self._end_unjudged(ctx, check, row, UnknownReason.FAILED)
            return
        try:
            await self._carry_on(ctx, check, row, current)
        except AuthorizationError, NotFoundError:
            # The starter may no longer read these runs or this agent: what they show
            # stays unread, and the agent is one nobody could check.
            await self._unknown(row, UnknownReason.NO_ACCESS)

    async def _carry_on(
        self, ctx: AuthContext, check: SkillCheck, row: SkillCheckAgent, current: UUID
    ) -> None:
        if row.dataset_run_id is None:
            stage = _next_stage(row, CheckMode(check.mode))
            # A quick check stops at a regression on the skill's questions, which is
            # cheap; a thorough one, paid for in full, asks the agent's own as well, so
            # its row shows where the change broke the agent.
            if stage is not None and (
                check.mode == CheckMode.THOROUGH.value
                or not await self._worse_already(ctx, current)
            ):
                dataset = await dataset_repo.get(
                    self.db, stage[0], organization_id=ctx.organization_id
                )
                if dataset is not None:
                    await self._run_stage(
                        ctx, check, row, Stage(stage[1], dataset, stage[2], stage[3])
                    )
                    return
            elif stage is not None:
                await skill_check_repo.update_agent(
                    self.db, row=row, values={"sample": SampleKind.OWN_NOT_ASKED.value}
                )
        await self._judge(ctx, check, row)

    async def _worse_already(self, ctx: AuthContext, run_id: UUID) -> bool:
        """Whether a first stage alone makes the agent worse, by the rule it is judged by."""
        comparison = await self.evals.compare(ctx, run_id, holdout_minimum=False)
        stage = _stage_comparison(comparison)
        return (
            rules.agent_state([stage], minimum=MIN_HOLDOUT_CASES, alpha=settings.EVAL_SIGNIFICANCE)
            is AgentState.WORSE
        )

    async def _judge(
        self,
        ctx: AuthContext,
        check: SkillCheck,
        row: SkillCheckAgent,
        *,
        unfinished: UnknownReason | None = None,
    ) -> None:
        """An agent's result from every stage it ran, their held-out questions pooled, and
        what each stage's questions came to on its own.

        Only stages whose run completed are judged. When a planned stage did not
        finish - `unfinished` says why, or its run says it did not complete, or the
        agent's own questions were planned and never asked - a regression the
        finished stages confirmed still makes the agent worse; any other result
        leaves it unknown, with what the finished stages counted. Read from the row
        and its runs, so judging it again gives the same answer.
        """
        planned: list[tuple[StageKind, UUID]] = [
            (kind, run_id)
            for kind, run_id in (
                ("skill_set", row.skill_set_run_id),
                (_own_kind(check), row.dataset_run_id),
            )
            if run_id is not None
        ]
        runs = [(kind, run_id) for kind, run_id in planned if await self._completed(ctx, run_id)]
        if unfinished is None and (len(runs) < len(planned) or _own_unasked(row)):
            unfinished = _unfinished_reason(row)
        if not runs:
            await self._unknown(row, unfinished or UnknownReason.FAILED)
            return
        compared = [
            (kind, run_id, await self.evals.compare(ctx, run_id, holdout_minimum=False))
            for kind, run_id in runs
        ]
        stages = [_stage_comparison(comparison) for _, _, comparison in compared]
        counted = [
            await self._stage_counts(ctx, kind, run_id, comparison)
            for kind, run_id, comparison in compared
        ]
        result = rules.pooled(stages, minimum=MIN_HOLDOUT_CASES, alpha=settings.EVAL_SIGNIFICANCE)
        state = rules.agent_state(
            stages, minimum=MIN_HOLDOUT_CASES, alpha=settings.EVAL_SIGNIFICANCE
        )
        reason = (
            None
            if state is not AgentState.UNKNOWN
            else UnknownReason.TOO_FEW_QUESTIONS
            if rules.too_few_questions(stages, minimum=MIN_HOLDOUT_CASES)
            else UnknownReason.INCONCLUSIVE
        )
        if row.sample == SampleKind.OWN_NOT_ASKED.value and state is not AgentState.WORSE:
            # Its own questions were left for the regression the skill's showed; without
            # it they are what would decide the agent, and nothing asks them by itself.
            state, reason = AgentState.UNKNOWN, UnknownReason.OWN_NOT_ASKED
        elif unfinished is not None and state is not AgentState.WORSE:
            state, reason = AgentState.UNKNOWN, unfinished
        await skill_check_repo.update_agent(
            self.db,
            row=row,
            values={
                "state": state.value,
                "unknown_reason": None if reason is None else reason.value,
                "fixed": result.check.fixed_confirmed + result.fixed_unconfirmed,
                "broken": result.check.regressions_confirmed + result.regressions_unconfirmed,
                "held_out": sum(int(entry["compared"]) for entry in counted),
                "fixed_confirmed": result.check.fixed_confirmed,
                "regressions_confirmed": result.check.regressions_confirmed,
                "noisy": rules.noisy(result),
                "stages": counted,
                "criteria": criterion_details(result.check.criteria, {}),
                "families": family_details(result.check.families, {}),
                "verdict_version": SKILL_CHECK_VERDICT_VERSION,
            },
        )

    async def _stage_counts(
        self, ctx: AuthContext, kind: StageKind, run_id: UUID, comparison: EvalComparisonRead
    ) -> dict[str, str | int]:
        """One stage's counts as `skill_check_agents.stages` keeps them."""
        run = await eval_run_repo.get(self.db, run_id, organization_id=ctx.organization_id)
        assert run is not None, "a run just compared is there"
        flips = Counter(case.flip for case in comparison.cases)
        counts = StageCounts(
            compared=flips["fixed"] + flips["regression"] + flips["unchanged"],
            fixed=flips["fixed"],
            broken=flips["regression"],
            unchanged=flips["unchanged"],
            unknown=flips["incomplete"] + comparison.not_compared + comparison.changed,
        )
        return {
            "kind": kind,
            "dataset_id": str(run.dataset_id),
            "eval_run_id": str(run_id),
            **counts.model_dump(),
        }

    async def _completed(self, ctx: AuthContext, run_id: UUID) -> bool:
        run = await eval_run_repo.get(self.db, run_id, organization_id=ctx.organization_id)
        return run is not None and run.status == EvalRunStatus.COMPLETED.value

    async def _end_unjudged(
        self, ctx: AuthContext, check: SkillCheck, row: SkillCheckAgent, reason: UnknownReason
    ) -> None:
        """End an agent whose stage did not finish on the stages that did, as `_judge`
        does, or unknown when the check's starter may not read them."""
        try:
            await self._judge(ctx, check, row, unfinished=reason)
        except AuthorizationError, NotFoundError:
            await self._unknown(row, UnknownReason.NO_ACCESS)

    async def _unknown(self, row: SkillCheckAgent, reason: UnknownReason) -> None:
        await skill_check_repo.update_agent(
            self.db,
            row=row,
            values={
                "state": AgentState.UNKNOWN.value,
                "unknown_reason": reason.value,
                "verdict_version": SKILL_CHECK_VERDICT_VERSION,
            },
        )

    async def _settle(self, check: SkillCheck, *, no_readers: bool = False) -> None:
        """Finish a check once every agent has a result.

        `no_readers` is a check started on a line no agent reads, which passes: the
        change reaches nobody. One whose agents were deleted since is no better.
        """
        rows = await skill_check_repo.list_agents(
            self.db, [check.id], organization_id=check.organization_id
        )
        states = [AgentState(row.state) for row in rows]
        if not all(state.settled for state in states):
            return
        await skill_check_repo.update(
            self.db,
            row=check,
            values={
                "status": CheckStatus.DONE.value,
                "verdict": (CheckVerdict.PASSED if no_readers else rules.verdict(states)).value,
                "finished_at": datetime.now(UTC),
            },
        )
        if check.source == CheckSource.SESSION.value:
            from app.services.skill_improvement import SkillImprovementService

            await SkillImprovementService(self.db).wake_for_check(
                check.id, organization_id=check.organization_id
            )

    async def sweep(self, *, limit: int = 50) -> int:
        """Queue one advance per running check that can move, so one that fails rolls back
        alone; a check waiting on runs still going leaves its place to one that can."""
        from app.worker import jobs

        found = await skill_check_repo.needing_advance(
            self.db,
            settled=[status.value for status in _SETTLED_RUNS],
            stale_before=datetime.now(UTC) - STALE_AFTER,
            limit=limit,
        )
        for organization_id, check_id in found:
            await enqueue(
                self.db,
                jobs.ADVANCE_SKILL_CHECK,
                jobs.AdvanceSkillCheck(organization_id=organization_id, check_id=check_id),
                organization_id=organization_id,
                dedupe_key=f"{check_id}:sweep",
                dedupe_active=True,
            )
        return len(found)

    async def _expire(self, check: SkillCheck, ctx: AuthContext | None) -> None:
        """End a check whose agents never settled: their runs are stopped, each agent is
        judged on the stages it finished, and the check is decided on.

        The platform ends its own runs here, so whether the starter may still read or
        stop them does not matter - a check stuck on that is the loop expiry ends. A
        starter who may no longer act leaves every unsettled agent unknown.
        """
        unsettled = [
            row
            for row in await skill_check_repo.list_agents(
                self.db, [check.id], organization_id=check.organization_id
            )
            if not AgentState(row.state).settled
        ]
        await self._end_runs(check, unsettled, now=datetime.now(UTC))
        for row in unsettled:
            if ctx is None:
                await self._unknown(row, UnknownReason.FAILED)
            else:
                await self._end_unjudged(ctx, check, row, UnknownReason.FAILED)
        await self._settle(check)

    async def _end_runs(
        self, check: SkillCheck, rows: list[SkillCheckAgent], *, now: datetime
    ) -> None:
        """Cancel the live eval runs of these agents and tell their starters they ended."""
        for row in rows:
            for run_id in (row.skill_set_run_id, row.dataset_run_id):
                if run_id is not None and await eval_run_repo.cancel_live(
                    self.db, run_id, organization_id=check.organization_id, now=now
                ):
                    run = await eval_run_repo.get(
                        self.db, run_id, organization_id=check.organization_id
                    )
                    assert run is not None, "a run just closed is there"
                    await NotificationService(self.db).eval_run_finished(run)

    async def _stop(self, check: SkillCheck) -> None:
        """Cancel a running check: its live runs end, and its unsettled agents are unknown."""
        now = datetime.now(UTC)
        rows = await skill_check_repo.list_agents(
            self.db, [check.id], organization_id=check.organization_id
        )
        await self._end_runs(check, rows, now=now)
        for row in rows:
            if not AgentState(row.state).settled:
                await self._unknown(row, UnknownReason.CANCELLED)
        await skill_check_repo.update(
            self.db,
            row=check,
            values={"status": CheckStatus.CANCELLED.value, "finished_at": now},
        )

    async def stop_for_session(self, check: SkillCheck) -> None:
        """Stop a running check because the session that started it stopped.

        The session's own access is what allows this, so the platform ends the runs
        itself - whether the person may still read or stop them does not matter, as
        when a check expires.
        """
        await self._stop(check)

    async def set_aside_for_session(self, check: SkillCheck) -> None:
        """Set aside a finished check its session can no longer decide: it moved to its next
        attempt, or ended without a decision. Like `stop_for_session`, the session's own
        access allows it, so it needs nobody's."""
        await skill_check_repo.update(
            self.db,
            row=check,
            values={
                "status": CheckStatus.DISCARDED.value,
                "outcome": CheckOutcome.DISCARD.value,
                "decided_at": datetime.now(UTC),
            },
        )

    async def after_run(self, organization_id: UUID, eval_run_id: UUID) -> None:
        """Queue the check an eval run belonged to, once the run has settled."""
        from app.worker import jobs

        row = await skill_check_repo.agent_for_run(
            self.db, eval_run_id, organization_id=organization_id
        )
        if row is not None:
            await enqueue(
                self.db,
                jobs.ADVANCE_SKILL_CHECK,
                jobs.AdvanceSkillCheck(organization_id=organization_id, check_id=row.check_id),
                organization_id=organization_id,
                dedupe_key=f"{row.check_id}:{eval_run_id}",
            )

    async def recompute_after_review(
        self, organization_id: UUID, eval_run_ids: list[UUID]
    ) -> RejudgedChecks:
        """Judge again the agents whose stage runs a person's verdict just changed.

        Each check is read as the person who started it, never with the reviewer's
        access. An agent a check could not run stays as it is; a decided check keeps
        its decision and shows what its runs now say. A check still running gets its
        verdict when its last agent settles.
        """
        result = RejudgedChecks()
        rows = await skill_check_repo.agents_for_runs(
            self.db, eval_run_ids, organization_id=organization_id
        )
        for check_id in sorted({row.check_id for row in rows}):
            affected = [
                row for row in rows if row.check_id == check_id and _rejudged(row, eval_run_ids)
            ]
            check = await skill_check_repo.get(
                self.db, check_id, organization_id=organization_id, lock=True
            )
            if check is None or check.status == CheckStatus.CANCELLED.value:
                result.skipped += len(affected)
                continue
            try:
                ctx = await PrincipalService(self.db).for_job(
                    organization_id=organization_id,
                    user_id=check.created_by_user_id,
                    api_key_id=check.created_by_api_key_id,
                )
            except AuthenticationError:
                ctx = None
            if ctx is None:
                result.skipped += len(affected)
                continue
            agents = await skill_check_repo.list_agents(
                self.db, [check.id], organization_id=organization_id
            )
            for row in agents:
                if _rejudged(row, eval_run_ids):
                    try:
                        await self._judge(ctx, check, row)
                    except AuthorizationError, NotFoundError:
                        result.skipped += 1
                        continue
                    result.judged += 1
            states = [AgentState(row.state) for row in agents]
            if check.status == CheckStatus.RUNNING.value or not all(s.settled for s in states):
                continue
            verdict = rules.verdict(states)
            if verdict.value == check.verdict:
                continue
            await skill_check_repo.update(self.db, row=check, values={"verdict": verdict.value})
            if check.source == CheckSource.SESSION.value:
                from app.services.skill_improvement import SkillImprovementService

                await SkillImprovementService(self.db).refresh_check_verdict(check, verdict)

        return result

    async def _check(
        self, ctx: AuthContext, skill_id: UUID, check_id: UUID, *, lock: bool = False
    ) -> SkillCheck:
        check = await skill_check_repo.get(
            self.db, check_id, organization_id=ctx.organization_id, skill_id=skill_id, lock=lock
        )
        if check is None:
            raise NotFoundError(message="Check not found", details={"check_id": check_id})
        return check

    async def read(self, ctx: AuthContext, skill_id: UUID, check_id: UUID) -> SkillCheckRead:
        """One check as the caller may see it. Needs `runs:view` and `skills:view`."""
        await self._readable_skill(ctx, skill_id)
        check = await self._check(ctx, skill_id, check_id)
        [read] = await self._reads(ctx, [check])
        return read

    async def list_checks(
        self, ctx: AuthContext, skill_id: UUID, *, fork_id: UUID | None, skip: int, limit: int
    ) -> SkillCheckList:
        """A line's checks, newest first."""
        await self._readable_skill(ctx, skill_id)
        checks, total = await skill_check_repo.list_for_skill(
            self.db,
            organization_id=ctx.organization_id,
            skill_id=skill_id,
            fork_id=fork_id,
            skip=skip,
            limit=limit,
        )
        return SkillCheckList(items=await self._reads(ctx, checks), total=total)

    async def awaiting(self, ctx: AuthContext) -> list[SkillCheckAwaiting]:
        """Checks a person started that are still running or wait for a decision, on skills
        the caller may edit - the ones they could decide - newest first."""
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(
                message="Reading a skill check needs runs:view",
                details={"permission": "runs:view"},
            )
        skills = await skill_repo.get_many(
            self.db,
            await skill_check_repo.open_skill_ids(self.db, organization_id=ctx.organization_id),
            organization_id=ctx.organization_id,
        )
        editable = await accessible_ids(
            self.db, ctx, skills.values(), Perm.SKILLS_EDIT, resource_type=SKILL
        )
        checks = await skill_check_repo.list_open(
            self.db,
            organization_id=ctx.organization_id,
            skill_ids=editable,
            limit=_AWAITING_LIMIT,
        )
        rows = await skill_check_repo.list_agents(
            self.db, [check.id for check in checks], organization_id=ctx.organization_id
        )
        agents = Counter(row.check_id for row in rows)
        forks = await skill_version_repo.get_forks(
            self.db,
            {check.fork_id for check in checks if check.fork_id is not None},
            organization_id=ctx.organization_id,
        )
        return [
            SkillCheckAwaiting(
                id=check.id,
                skill_id=check.skill_id,
                skill_name=skills[check.skill_id].name,
                line=_line_ref(None if check.fork_id is None else forks.get(check.fork_id)),
                status=CheckStatus(check.status),
                verdict=None if check.verdict is None else CheckVerdict(check.verdict),
                proposal_id=check.proposal_id,
                agents=agents[check.id],
                created_at=check.created_at,
            )
            for check in checks
        ]

    async def _readable_skill(self, ctx: AuthContext, skill_id: UUID) -> Skill:
        if not PrincipalService.holds(ctx, Perm.RUNS_VIEW):
            raise AuthorizationError(
                message="Reading a skill check needs runs:view",
                details={"permission": "runs:view"},
            )
        return await self.versions.skill_for(ctx, skill_id, Perm.SKILLS_VIEW)

    async def _refuse_session_owned(self, check: SkillCheck, *, from_session: bool) -> None:
        """Refuse deciding or stopping a check a skill session started, except from that
        session, so the session and its check cannot end in two different decisions."""
        if check.source != CheckSource.SESSION.value or from_session:
            return
        sessions = await skill_improvement_repo.sessions_of_checks(
            self.db, [check.id], organization_id=check.organization_id
        )
        raise ConcurrentChangeError(
            message="This check belongs to an improvement session; decide it in the session",
            code="DECIDE_IN_SESSION",
            details={"check_id": check.id, "session_id": sessions.get(check.id)},
        )

    async def _reads(self, ctx: AuthContext, checks: Sequence[SkillCheck]) -> list[SkillCheckRead]:
        rows = await skill_check_repo.list_agents(
            self.db, [check.id for check in checks], organization_id=ctx.organization_id
        )
        sessions = await skill_improvement_repo.sessions_of_checks(
            self.db, [check.id for check in checks], organization_id=ctx.organization_id
        )
        searched_skills = await skill_repo.get_many(
            self.db,
            list({check.skill_id for check in checks if check.search_source is not None}),
            organization_id=ctx.organization_id,
        )
        by_check: dict[UUID, list[SkillCheckAgent]] = {}
        for row in rows:
            by_check.setdefault(row.check_id, []).append(row)
        moved = await agent_repo.get_many(
            self.db,
            sorted({check.agent_id for check in checks if check.agent_id is not None}),
            organization_id=ctx.organization_id,
        )
        shown_agents = await accessible_ids(
            self.db, ctx, list(moved.values()), Perm.AGENTS_VIEW, resource_type=AGENT
        )
        reads: list[SkillCheckRead] = []
        for check in checks:
            mine = by_check.get(check.id, [])
            fork = (
                None
                if check.fork_id is None
                else await skill_version_repo.get_fork(
                    self.db,
                    check.fork_id,
                    organization_id=ctx.organization_id,
                    skill_id=check.skill_id,
                )
            )
            base = await skill_version_repo.get_version(
                self.db,
                check.base_version_id,
                organization_id=ctx.organization_id,
                skill_id=check.skill_id,
            )
            assert base is not None, "a check's base version goes with the check"
            stages = await self._stored_stages(ctx, check, mine)
            agents, hidden, hidden_unknown = await self._agent_reads(ctx, mine, stages)
            status = CheckStatus(check.status)
            verdict = None if check.verdict is None else CheckVerdict(check.verdict)
            room_hidden = await hidden_room_sources(self.db, ctx, check.source_room_ids)
            text_hidden = room_hidden or (
                check.search_source is not None
                and not await may_read_text(
                    self.db, ctx, searched_skills[check.skill_id], check.search_source
                )
            )
            reads.append(
                SkillCheckRead(
                    id=check.id,
                    skill_id=check.skill_id,
                    result_hash=result_hash(check, mine),
                    source=CheckSource(check.source),
                    agent_id=check.agent_id if check.agent_id in shown_agents else None,
                    candidate_version_id=check.candidate_version_id,
                    candidate=CandidateText(
                        description=base.description
                        if room_hidden
                        else check.candidate_description,
                        content="" if text_hidden else check.candidate_content,
                        manifest_metadata=None
                        if room_hidden
                        else check.candidate_manifest_metadata,
                    ),
                    text_hidden=text_hidden,
                    status=status,
                    verdict=verdict,
                    warnings=["within_noise"]
                    if any(row.state == AgentState.WITHIN_NOISE.value or row.noisy for row in mine)
                    else [],
                    outcomes=(
                        rules.update_outcomes(verdict)
                        if check.agent_id is not None
                        else rules.outcomes(verdict, fork=check.fork_id is not None)
                    )
                    if status is CheckStatus.DONE and verdict is not None
                    else [],
                    outcome=None if check.outcome is None else CheckOutcome(check.outcome),
                    proposal_id=check.proposal_id,
                    session_id=sessions.get(check.id),
                    applied_version_id=check.applied_version_id,
                    no_readers=not mine and verdict is CheckVerdict.PASSED,
                    created_at=check.created_at,
                    finished_at=check.finished_at,
                    line=_line_ref(fork),
                    base_version=VersionRef(id=base.id, number=base.number, fork_id=base.fork_id),
                    mode=CheckMode(check.mode),
                    description_changed=check.description_changed,
                    agents=agents,
                    hidden=hidden,
                    hidden_unknown=hidden_unknown,
                    expected_usd=check.expected_usd,
                    at_most_usd=check.at_most_usd,
                    org_remaining_usd=None,
                    affordable=True,
                )
            )
        return reads

    async def _stored_stages(
        self, ctx: AuthContext, check: SkillCheck, rows: Sequence[SkillCheckAgent]
    ) -> dict[UUID, list[Stage]]:
        """Each agent's stages as the check ran them, read back from its rows."""
        skill = await skill_repo.get(self.db, check.skill_id, organization_id=ctx.organization_id)
        test_set = None if skill is None else await self._test_set(ctx, skill)
        ids = {row.dataset_id for row in rows if row.dataset_id is not None}
        datasets = {
            dataset.id: dataset
            for dataset_id in ids
            if (
                dataset := await dataset_repo.get(
                    self.db, dataset_id, organization_id=ctx.organization_id
                )
            )
        }
        asked = await eval_run_repo.asked_counts(
            self.db,
            [
                run_id
                for row in rows
                for run_id in (row.skill_set_run_id, row.dataset_run_id)
                if run_id is not None
            ],
            organization_id=ctx.organization_id,
        )
        stages: dict[UUID, list[Stage]] = {}
        for row in rows:
            mine: list[Stage] = []
            if row.skill_set_run_id is not None and test_set is not None:
                mine.append(
                    Stage(
                        "skill_set",
                        test_set,
                        check.skill_set_case_ids,
                        asked=asked.get(row.skill_set_run_id),
                    )
                )
            own = datasets.get(row.dataset_id) if row.dataset_id else None
            if own is not None and (
                row.dataset_run_id is not None or row.state in ("queued", "running")
            ):
                mine.append(
                    Stage(
                        _own_kind(check),
                        own,
                        row.sample_case_ids,
                        asked=None if row.dataset_run_id is None else asked.get(row.dataset_run_id),
                    )
                )
            stages[row.agent_id] = mine
        return stages

    async def _agent_reads(
        self,
        ctx: AuthContext,
        rows: Sequence[SkillCheckAgent],
        stages: dict[UUID, list[Stage]],
    ) -> tuple[list[SkillCheckAgentRead], int, int]:
        agents = await agent_repo.get_many(
            self.db, sorted({row.agent_id for row in rows}), organization_id=ctx.organization_id
        )
        visible = await accessible_ids(
            self.db, ctx, list(agents.values()), Perm.AGENTS_VIEW, resource_type=AGENT
        )
        datasets = {stage.dataset.id: stage.dataset for found in stages.values() for stage in found}
        readable = await accessible_ids(
            self.db, ctx, list(datasets.values()), Perm.DATASETS_VIEW, resource_type=DATASET
        )
        owners = await readable_criterion_skill_ids(
            self.db,
            ctx,
            {
                parsed.skill_id
                for row in rows
                for item in row.criteria or []
                if (parsed := VerdictCriterion.model_validate(item)).skill_id is not None
            },
        )
        reads: list[SkillCheckAgentRead] = []
        hidden = hidden_unknown = 0
        for row in rows:
            agent = agents.get(row.agent_id)
            if agent is None or agent.id not in visible:
                hidden += 1
                hidden_unknown += row.state == AgentState.UNKNOWN.value
                continue
            counted = {entry["eval_run_id"]: entry for entry in row.stages}
            mine = stages.get(row.agent_id, [])
            # FK columns can be cleared by retention; the stored result still
            # remembers every source that contributed to its pooled criteria.
            expected_runs = {
                str(run_id)
                for run_id in (row.skill_set_run_id, row.dataset_run_id)
                if run_id is not None
            } | set(counted)
            represented_runs = {
                str(run_id) for stage in mine if (run_id := _run_of(row, stage.kind)) is not None
            }
            expected_datasets = {entry["dataset_id"] for entry in row.stages}
            criteria = [VerdictCriterion.model_validate(item) for item in row.criteria or []]
            families = [VerdictFamily.model_validate(item) for item in row.families or []]
            if (
                not PrincipalService.holds(ctx, Perm.RUNS_VIEW)
                or not expected_runs
                or not expected_runs <= represented_runs
                or not expected_datasets <= {str(stage.dataset.id) for stage in mine}
                or any(stage.dataset.id not in readable for stage in mine)
                or any(
                    (item.skill is not None or item.skill_id is not None)
                    and (item.skill_id is None or item.skill_id not in owners)
                    for item in criteria
                )
            ):
                criteria = []
                families = []
            reads.append(
                SkillCheckAgentRead(
                    agent=AgentRef(id=agent.id, name=agent.name),
                    via_specialist=row.via_specialist,
                    agent_version=row.agent_version,
                    state=AgentState(row.state),
                    unknown_reason=None
                    if row.unknown_reason is None
                    else UnknownReason(row.unknown_reason),
                    sample=None if row.sample is None else SampleKind(row.sample),
                    stages=[
                        CheckStage(
                            kind=stage.kind,
                            dataset_id=stage.dataset.id if stage.dataset.id in readable else None,
                            dataset_name=stage.dataset.name
                            if stage.dataset.id in readable
                            else None,
                            cases=stage.asked
                            if stage.asked is not None
                            else len(stage.case_ids)
                            if stage.case_ids is not None
                            else stage.dataset.case_count,
                            eval_run_id=_run_of(row, stage.kind)
                            if stage.dataset.id in readable
                            else None,
                            counts=StageCounts.model_validate(
                                counted[str(_run_of(row, stage.kind))]
                            )
                            if stage.dataset.id in readable
                            and str(_run_of(row, stage.kind)) in counted
                            else None,
                        )
                        for stage in stages.get(row.agent_id, [])
                    ],
                    fixed=row.fixed or 0,
                    broken=row.broken or 0,
                    held_out=row.held_out or 0,
                    fixed_confirmed=row.fixed_confirmed or 0,
                    regressions_confirmed=row.regressions_confirmed or 0,
                    noisy=bool(row.noisy),
                    criteria=criteria,
                    families=families,
                    expected_usd=row.expected_usd,
                    at_most_usd=row.at_most_usd,
                )
            )
        return reads, hidden, hidden_unknown

    async def cancel(
        self, ctx: AuthContext, skill_id: UUID, check_id: UUID, *, from_session: bool = False
    ) -> SkillCheckRead:
        """Stop a running check; the runs it started are cancelled with it.

        Edit access to the skill is what allows it, so the platform ends the runs
        itself, as when a check expires: the runs of an agent the caller may not see
        or edit stop too, and none is named. A check a skill session started is
        stopped through that session only.
        """
        await self.versions.skill_for(ctx, skill_id, Perm.SKILLS_EDIT, archived_ok=True)
        check = await self._check(ctx, skill_id, check_id, lock=True)
        await self._refuse_session_owned(check, from_session=from_session)
        if check.status != CheckStatus.RUNNING.value:
            raise AlreadyExistsError(
                message="The check is not running", details={"check_id": check.id}
            )
        await self._stop(check)
        return await self.read(ctx, skill_id, check.id)

    async def stop_for_archive(self, skill: Skill) -> int:
        """Stop the skill's running checks that no session started, as its archive does.

        Returns:
            How many were stopped.
        """
        checks = await skill_check_repo.running_for_skill(
            self.db, organization_id=skill.organization_id, skill_id=skill.id
        )
        for check in checks:
            await self._stop(check)
        return len(checks)

    async def stop_for_proposal(self, ctx: AuthContext, skill_id: UUID, proposal_id: UUID) -> None:
        """Stop the running checks of a proposal discarded or withdrawn: nothing they find
        can be applied any more.

        Whoever closed the proposal may close its checks, so the platform ends their
        runs, as when a check expires - whether that person may stop runs somebody else
        started does not matter.
        """
        for found in await skill_check_repo.open_for_proposal(
            self.db, proposal_id, organization_id=ctx.organization_id
        ):
            # A finished check is never locked here: applying it holds the check and then
            # claims the proposal, the order a lock here would invert.
            if found.status != CheckStatus.RUNNING.value:
                continue
            check = await skill_check_repo.get(
                self.db, found.id, organization_id=ctx.organization_id, skill_id=skill_id, lock=True
            )
            if check is None or check.status != CheckStatus.RUNNING.value:
                continue
            await self._stop(check)

    async def decidable_for_session(
        self, ctx: AuthContext, skill_id: UUID, check_id: UUID
    ) -> SkillCheck:
        """A session's finished, undecided check, locked, on a line nobody joined, left or
        republished since it ran - what a session decides through its own outcomes.

        Raises:
            AlreadyExistsError: It was decided already.
            ConcurrentChangeError: It is still running, or the line or its agents changed.
        """
        _, check, _ = await self._decidable(ctx, skill_id, check_id, None, from_session=True)
        return check

    async def _decidable(
        self,
        ctx: AuthContext,
        skill_id: UUID,
        check_id: UUID,
        outcome: CheckOutcome | None,
        *,
        from_session: bool,
    ) -> tuple[Skill, SkillCheck, list[SkillCheckAgent]]:
        """A finished, undecided check that offers `outcome`, measured on the line as it is.

        Locks the skill, then the fork, then the check - the order every write to a
        skill's versions takes - so two decisions on one skill queue instead of
        deadlocking. `outcome` `None` asks only for a decidable check.

        Raises:
            NotFoundError: The skill or the check is not the caller's to change.
            AlreadyExistsError: It was decided already.
            ConcurrentChangeError: It is still running; the line, an agent of it or
                the proposal it checked changed since.
            BadRequestError: The outcome is not one this result offers.
        """
        skill = await self.versions.skill_for(ctx, skill_id, Perm.SKILLS_EDIT)
        await skill_repo.lock(self.db, skill.id)
        found = await self._check(ctx, skill_id, check_id)
        if found.fork_id is not None:
            await skill_version_repo.get_fork(
                self.db,
                found.fork_id,
                organization_id=ctx.organization_id,
                skill_id=skill.id,
                lock=True,
            )
        check = await self._check(ctx, skill_id, check_id, lock=True)
        if await hidden_room_sources(self.db, ctx, check.source_room_ids):
            raise NotFoundError(message="Check not found", details={"check_id": check_id})
        await self._refuse_session_owned(check, from_session=from_session)
        status = CheckStatus(check.status)
        if status.decided:
            raise AlreadyExistsError(
                message="This check was already decided", details={"check_id": check.id}
            )
        if status is not CheckStatus.DONE or check.verdict is None:
            raise ConcurrentChangeError(
                message="The check has not finished", details={"check_id": check.id}
            )
        rows = await skill_check_repo.list_agents(
            self.db, [check.id], organization_id=ctx.organization_id
        )
        if outcome is not None and outcome not in (
            rules.update_outcomes(CheckVerdict(check.verdict))
            if check.agent_id is not None
            else rules.outcomes(CheckVerdict(check.verdict), fork=check.fork_id is not None)
        ):
            raise BadRequestError(
                message="This check's result does not offer that",
                details={"outcome": outcome.value, "verdict": check.verdict},
            )
        drift = await self._drift(ctx, skill, check)
        if drift is not None:
            raise drift
        await self._refuse_rewritten(ctx, check)
        return skill, check, rows

    async def _drift(
        self, ctx: AuthContext, skill: Skill, check: SkillCheck
    ) -> ConcurrentChangeError | None:
        """Why the line is no longer the one a check measured, or `None` when it still is:
        a newer version, or agents that started or stopped following it or were published
        again since."""
        if check.agent_id is not None:
            return await self._update_drift(ctx, skill, check)
        fork, base = await self._line(ctx, skill, check.fork_id)
        if base.id != check.base_version_id:
            return ConcurrentChangeError(
                message=(
                    f"'{skill.name}' changed since this was checked. Check the change again "
                    "against the newest version."
                ),
                details={"check_id": check.id, "version": base.number},
            )
        rows = await skill_check_repo.list_agents(
            self.db, [check.id], organization_id=ctx.organization_id
        )
        measured = {row.agent_id: row.agent_version for row in rows}
        now = {
            user.agent.id: (user.agent, user.agent_version)
            for user in _per_agent(
                await self.agents.line_agents(skill, None if fork is None else fork.id)
            )
        }
        changed = [
            agent for agent_id, (agent, version) in now.items() if measured.get(agent_id) != version
        ]
        gone = await agent_repo.get_many(
            self.db,
            [agent_id for agent_id in measured if agent_id not in now],
            organization_id=ctx.organization_id,
        )
        changed += list(gone.values())
        if not changed:
            return None
        visible = await accessible_ids(
            self.db, ctx, changed, Perm.AGENTS_CONFIGURATION, resource_type=AGENT
        )
        return ConcurrentChangeError(
            message=(
                "The agents of this line changed since the check: some started or stopped "
                "following it, or were published again. Check the change again."
            ),
            details={
                "agents": [agent.name for agent in changed if agent.id in visible],
                "hidden": sum(agent.id not in visible for agent in changed),
            },
        )

    async def _update_drift(
        self, ctx: AuthContext, skill: Skill, check: SkillCheck
    ) -> ConcurrentChangeError | None:
        """Why a pinned agent's update no longer measures what it would do, or `None`.

        Takes the agent's lock after the check's, so nothing publishes or promotes it
        between this reading and the move. Accepting publishes from the agent's newest
        version, so a newer one than its served version is a change nobody measured.
        """
        assert check.agent_id is not None
        await agent_repo.get(
            self.db, check.agent_id, organization_id=ctx.organization_id, for_update=True
        )
        found = await self.agents.pinned_agent(skill, check.agent_id)
        newest = await agent_repo.newest_version(
            self.db, agent_id=check.agent_id, organization_id=ctx.organization_id
        )
        rows = await skill_check_repo.list_agents(
            self.db, [check.id], organization_id=ctx.organization_id
        )
        measured = {row.agent_id: row.agent_version for row in rows}
        if (
            isinstance(found, tuple)
            and newest is not None
            and newest.version == measured.get(check.agent_id)
        ):
            user, number = found
            pinned = await skill_version_repo.get_by_numbers(
                self.db,
                organization_id=ctx.organization_id,
                skill_id=skill.id,
                fork_id=None,
                numbers={number},
            )
            if (
                pinned.get(number) is not None
                and pinned[number].id == check.base_version_id
                and measured.get(user.agent.id) == user.agent_version
                and skill.latest_version_id == check.candidate_version_id
            ):
                return None
        return ConcurrentChangeError(
            message=(
                f"The agent or '{skill.name}' changed since this was checked: it was published "
                "or moved again, or main has a newer version. Check the update again."
            ),
            details={"check_id": check.id},
        )

    async def checked_update(
        self,
        ctx: AuthContext,
        skill_id: UUID,
        agent_id: UUID,
        check_id: UUID,
        *,
        acknowledged: bool,
    ) -> SkillCheck:
        """The finished check that lets this pinned agent move to main's newest version.

        Locks as :meth:`_decidable` does; the caller moves the agent and then records
        the decision with :meth:`record_decision`.

        Raises:
            NotFoundError: The skill or the check is not the caller's to change.
            BadRequestError: The check is of another agent or of a line's change, the
                update made the agent worse, or an unknown result was not acknowledged.
            ConcurrentChangeError: It is running, or the agent or main moved since.
            AlreadyExistsError: It was decided already.
        """
        _, check, rows = await self._decidable(ctx, skill_id, check_id, None, from_session=False)
        if check.agent_id is None or check.agent_id != agent_id:
            raise refused_field("check_id", "This check is not of this agent's update")
        if any(row.state == AgentState.WORSE.value for row in rows):
            raise refused_field(
                "check_id", "Main's newest version made this agent worse, so it stays pinned"
            )
        self._refuse_unacknowledged(check, rows, acknowledged)
        return check

    async def _refuse_rewritten(self, ctx: AuthContext, check: SkillCheck) -> None:
        """Refuse a check whose proposal says something else now than what it measured."""
        if check.proposal_id is None:
            return
        proposal = await skill_proposal_repo.get(
            self.db, check.proposal_id, organization_id=ctx.organization_id
        )
        if proposal is None or proposal.status != ProposalStatus.PENDING.value:
            raise ConcurrentChangeError(
                message="The change was decided elsewhere since it was checked.",
                details={"check_id": check.id, "proposal_id": check.proposal_id},
            )
        if _proposal_digest(proposal) != check.candidate_hash:
            raise ConcurrentChangeError(
                message="The change was rewritten since it was checked. Check it again.",
                details={"check_id": check.id, "proposal_id": proposal.id},
            )

    @staticmethod
    def _refuse_unacknowledged(
        check: SkillCheck, rows: Sequence[SkillCheckAgent], acknowledged: bool
    ) -> None:
        if not acknowledged and any(row.state == AgentState.UNKNOWN.value for row in rows):
            raise refused_field(
                "acknowledge_unknown",
                "Some agents could not be checked. Acknowledge them to go on",
            )

    async def apply(
        self,
        ctx: AuthContext,
        skill_id: UUID,
        check_id: UUID,
        data: SkillCheckApply,
        *,
        from_session: bool = False,
        merged_from_id: UUID | None = None,
    ) -> SkillCheckApplied:
        """Make the checked text the line's newest version.

        A change that made agents worse is applied only with `pin_worse`, which
        first moves each of them, as a new published version, to the version it
        reads now - in this transaction, so none of them serves the change even once.

        `merged_from_id` names the fork version a merge onto main took in: main then
        takes the checked files too, as the check served them.

        Raises:
            AuthorizationError: `pin_worse` names agents the caller may not publish.
            BadRequestError: The result offers no apply, an agent was not acknowledged,
                or a worse agent reads the skill through a specialist.
        """
        skill, check, rows = await self._decidable(
            ctx, skill_id, check_id, None, from_session=from_session
        )
        _refuse_update(check)
        blocked = check.verdict == CheckVerdict.BLOCKED.value
        if blocked and not data.pin_worse:
            raise refused_field(
                "pin_worse", "The change made agents worse. Pin them, or pick another way"
            )
        outcome = CheckOutcome.APPLY_AND_PIN if blocked else CheckOutcome.APPLY
        if outcome not in rules.outcomes(
            CheckVerdict(check.verdict), fork=check.fork_id is not None
        ):
            raise BadRequestError(
                message="This check's result does not offer that",
                details={"outcome": outcome.value, "verdict": check.verdict},
            )
        self._refuse_unacknowledged(check, rows, data.acknowledge_unknown)
        pinned: list[AgentRef] = []
        if blocked:
            pinned = await self._pin_worse(ctx, skill, check, rows, note=data.note)
        if check.proposal_id is not None:
            from app.services.skill_proposal import SkillProposalService

            proposal = await skill_proposal_repo.get(
                self.db, check.proposal_id, organization_id=ctx.organization_id
            )
            assert proposal is not None, "a check keeps its proposal while it is pending"
            await SkillProposalService(self.db).apply(
                ctx, proposal.id, ProposalDecision(revision=proposal.revision), checked=True
            )
            fork, base = await self._line(ctx, skill, check.fork_id)
            version = base
        elif merged_from_id is not None:
            version = await self._take_in(ctx, skill, check, merged_from_id)
        else:
            created = await self.versions.edit(
                ctx,
                skill.id,
                SkillVersionCreate(
                    fork_id=check.fork_id,
                    base_version_id=check.base_version_id,
                    description=check.candidate_description,
                    content=check.candidate_content,
                    manifest_metadata=check.candidate_manifest_metadata,
                ),
            )
            version = await skill_version_repo.get_version(
                self.db, created.id, organization_id=ctx.organization_id, skill_id=skill.id
            )
            assert version is not None
        await self.record_decision(
            ctx, check, outcome, version.id, acknowledged=data.acknowledge_unknown
        )
        return SkillCheckApplied(
            version=await self.versions.read_version(ctx, skill.id, version.id), pinned=pinned
        )

    async def _take_in(
        self, ctx: AuthContext, skill: Skill, check: SkillCheck, merged_from_id: UUID
    ) -> SkillVersion:
        """Write a merge of a fork onto main as main's newest version, files and all."""
        from app.services.skills import SkillService

        assert check.fork_id is None, "a merge onto main is checked on main"
        locked = await skill_repo.lock(self.db, skill.id)
        assert locked is not None, "the skill was read in this transaction"
        assert locked.latest_version_id == check.base_version_id, "a moved line is not decidable"
        candidate = _candidate_of(check)
        return await SkillService(self.db).take_in(
            ctx,
            locked,
            description=candidate.description,
            content=candidate.content,
            files=candidate.resources,
            manifest_metadata=candidate.manifest_metadata,
            merged_from_id=merged_from_id,
        )

    async def _pin_worse(
        self,
        ctx: AuthContext,
        skill: Skill,
        check: SkillCheck,
        rows: Sequence[SkillCheckAgent],
        *,
        note: str | None,
    ) -> list[AgentRef]:
        worse = [row for row in rows if row.state == AgentState.WORSE.value]
        agents = await agent_repo.get_many(
            self.db, [row.agent_id for row in worse], organization_id=ctx.organization_id
        )
        publishable = await accessible_ids(
            self.db, ctx, list(agents.values()), Perm.AGENTS_PUBLISH, resource_type=AGENT
        )
        refused = [agents[row.agent_id] for row in worse if row.agent_id not in publishable]
        if refused:
            visible = await accessible_ids(
                self.db, ctx, refused, Perm.AGENTS_VIEW, resource_type=AGENT
            )
            raise AuthorizationError(
                message=(
                    "Pinning the agents this change made worse needs publishing them. Ask "
                    "their owners, or pick another way."
                ),
                details={
                    "agents": [agent.name for agent in refused if agent.id in visible],
                    "hidden": sum(agent.id not in visible for agent in refused),
                },
            )
        through_specialist = [agents[row.agent_id].name for row in worse if row.via_specialist]
        if through_specialist:
            raise BadRequestError(
                message=(
                    "Some agents that got worse use the skill through a specialist, which is "
                    "changed in their Builder"
                ),
                details={"agents": through_specialist},
            )
        base = await skill_version_repo.get_version(
            self.db,
            check.base_version_id,
            organization_id=ctx.organization_id,
            skill_id=check.skill_id,
        )
        assert base is not None
        for row in worse:
            await self.agents.change_binding(
                ctx,
                skill.id,
                row.agent_id,
                SkillBindingChange(state="pinned", version=base.number, note=note),
            )
        # An environment that waits for promotion keeps serving its old agent version,
        # whose binding follows main - it would serve the change it got worse with.
        unmoved = {user.agent.id for user in await self.agents.line_agents(skill, None)}
        still = [agents[row.agent_id].name for row in worse if row.agent_id in unmoved]
        if still:
            raise BadRequestError(
                message=(
                    "Some agents that got worse serve the skill in an environment that waits "
                    "for promotion, which pinning does not reach. Move those environments off "
                    "main first, or pick another way."
                ),
                details={"agents": still},
            )
        return [AgentRef(id=row.agent_id, name=agents[row.agent_id].name) for row in worse]

    async def fork(
        self,
        ctx: AuthContext,
        skill_id: UUID,
        check_id: UUID,
        data: SkillCheckFork,
        *,
        from_session: bool = False,
    ) -> SkillCheckForked:
        """Make the checked text a new fork, and move the agents `data.agent_ids` names onto it.

        Main stays as it is. With no `agent_ids` the agents the change helped move, and
        one of them the caller may not edit stays on main; an empty list moves none. An
        agent the caller may publish moves at once; one they may only edit moves in its
        draft.

        Raises:
            AuthorizationError: `agent_ids` names an agent the caller may not edit.
            BadRequestError: `agent_ids` names an agent the check did not ask or the
                caller may not see, or one reading the skill through a specialist.
        """
        skill, check, rows = await self._decidable(
            ctx, skill_id, check_id, CheckOutcome.FORK_FOR_HELPED, from_session=from_session
        )
        self._refuse_unacknowledged(check, rows, data.acknowledge_unknown)
        chosen = _chosen_for_fork(
            rows if data.agent_ids is None else await self._seen(ctx, rows), data.agent_ids
        )
        agents = await agent_repo.get_many(
            self.db, [row.agent_id for row in chosen], organization_id=ctx.organization_id
        )
        editable = await accessible_ids(
            self.db, ctx, list(agents.values()), Perm.AGENTS_EDIT, resource_type=AGENT
        )
        if data.agent_ids is not None and (
            refused := [row.agent_id for row in chosen if row.agent_id not in editable]
        ):
            named = sorted(agents[agent_id].name for agent_id in refused)
            raise AuthorizationError(
                message=f"You may not edit {', '.join(named)}. Pick only agents you may edit",
                details={"agent_ids": refused, "agents": named},
            )
        created = await self.versions.create_fork(
            ctx, skill.id, SkillForkCreate(name=data.name, from_version_id=check.base_version_id)
        )
        fork = await skill_version_repo.get_fork(
            self.db, created.id, organization_id=ctx.organization_id, skill_id=skill.id, lock=True
        )
        assert fork is not None
        base = await skill_version_repo.get_version(
            self.db,
            check.base_version_id,
            organization_id=ctx.organization_id,
            skill_id=check.skill_id,
        )
        assert base is not None
        proposal = (
            None
            if check.proposal_id is None
            else await skill_proposal_repo.get(
                self.db, check.proposal_id, organization_id=ctx.organization_id
            )
        )
        from app.services.skill_proposal import replaces_files, version_source

        resources = base.resources
        if proposal is not None and (proposal.resources or replaces_files(proposal)):
            manifest, bodies = manifest_of(
                (name, base.resources.get(name, {}).get("description"), content)
                for name, content in sorted(proposal.resources.items())
            )
            await skill_version_repo.put_files(
                self.db, organization_id=ctx.organization_id, skill_id=skill.id, bodies=bodies
            )
            resources = manifest if replaces_files(proposal) else {**base.resources, **manifest}
        version = await self.versions.record_fork(
            ctx,
            fork,
            description=check.candidate_description,
            content=check.candidate_content,
            manifest_metadata=check.candidate_manifest_metadata,
            resources=resources,
            source=version_source(proposal) if proposal is not None else _source_of(check),
            proposal_id=check.proposal_id,
        )
        moved: list[AgentRef] = []
        draft_only: list[AgentRef] = []
        for row in chosen:
            if row.agent_id not in editable:
                continue
            changed = await self.agents.change_binding(
                ctx, skill.id, row.agent_id, SkillBindingChange(state="fork", fork_id=fork.id)
            )
            ref = AgentRef(id=row.agent_id, name=agents[row.agent_id].name)
            (moved if changed.published else draft_only).append(ref)
        if check.proposal_id is not None:
            await self._close_proposal(ctx, check.proposal_id, applied=True)
        await self.record_decision(
            ctx,
            check,
            CheckOutcome.FORK_FOR_HELPED,
            version.id,
            acknowledged=data.acknowledge_unknown,
        )
        forks = await self.versions.list_forks(ctx, skill.id)
        read = next(item for item in forks.items if item.id == fork.id)
        return SkillCheckForked(fork=read, moved=moved, draft_only=draft_only)

    async def _seen(
        self, ctx: AuthContext, rows: Sequence[SkillCheckAgent]
    ) -> list[SkillCheckAgent]:
        """The check's rows of agents the caller may see; a hidden one is never confirmed."""
        agents = await agent_repo.get_many(
            self.db, [row.agent_id for row in rows], organization_id=ctx.organization_id
        )
        visible = await accessible_ids(
            self.db, ctx, list(agents.values()), Perm.AGENTS_VIEW, resource_type=AGENT
        )
        return [row for row in rows if row.agent_id in visible]

    async def discard(
        self, ctx: AuthContext, skill_id: UUID, check_id: UUID, *, from_session: bool = False
    ) -> SkillCheckRead:
        """Refuse the change; a pending proposal it checked is discarded with it."""
        skill = await self.versions.skill_for(ctx, skill_id, Perm.SKILLS_EDIT, archived_ok=True)
        # The skill first, as every decision on a check takes it, so an apply and a discard
        # queue; then the proposal before the check, as discarding the proposal does.
        await skill_repo.lock(self.db, skill.id)
        proposal_id = (await self._check(ctx, skill_id, check_id)).proposal_id
        if proposal_id is not None:
            await skill_proposal_repo.lock(
                self.db, proposal_id, organization_id=ctx.organization_id
            )
        check = await self._check(ctx, skill_id, check_id, lock=True)
        await self._refuse_session_owned(check, from_session=from_session)
        if CheckStatus(check.status).decided:
            raise AlreadyExistsError(
                message="This check was already decided", details={"check_id": check.id}
            )
        if check.status == CheckStatus.RUNNING.value:
            await self.cancel(ctx, skill_id, check.id, from_session=from_session)
        if check.proposal_id is not None:
            await self._close_proposal(ctx, check.proposal_id, applied=False)
        await skill_check_repo.update(
            self.db,
            row=check,
            values={
                "status": CheckStatus.DISCARDED.value,
                "outcome": CheckOutcome.DISCARD.value,
                "decided_at": datetime.now(UTC),
            },
        )
        return await self.read(ctx, skill_id, check.id)

    async def _close_proposal(self, ctx: AuthContext, proposal_id: UUID, *, applied: bool) -> None:
        from app.services.skill_proposal import SkillProposalService

        proposal = await skill_proposal_repo.get(
            self.db, proposal_id, organization_id=ctx.organization_id
        )
        if proposal is None or proposal.status != ProposalStatus.PENDING.value:
            return
        proposals = SkillProposalService(self.db)
        decision = ProposalDecision(revision=proposal.revision)
        if applied:
            await proposals.mark_forked(ctx, proposal.id, decision)
        else:
            await proposals.discard(ctx, proposal.id, decision)

    async def record_decision(
        self,
        ctx: AuthContext,
        check: SkillCheck,
        outcome: CheckOutcome,
        version_id: UUID,
        *,
        acknowledged: bool,
    ) -> None:
        """Close a check with what was done with it, and the version it left in place."""
        status = (
            CheckStatus.FORKED if outcome is CheckOutcome.FORK_FOR_HELPED else CheckStatus.APPLIED
        )
        await skill_check_repo.update(
            self.db,
            row=check,
            values={
                "status": status.value,
                "outcome": outcome.value,
                "applied_version_id": version_id,
                "decided_at": datetime.now(UTC),
                "acknowledged_unknown_by_user_id": ctx.user_id if acknowledged else None,
            },
        )

    async def passed_for(
        self, ctx: AuthContext, proposal: SkillProposal, check_id: UUID
    ) -> SkillCheck:
        """The finished check of exactly this proposal on the line's newest version.

        The gate every automatic change path goes through before it is live.

        Raises:
            BadRequestError: There is no such check, it measured another text or an
                older version, or its result does not allow applying.
        """
        check = await skill_check_repo.get(self.db, check_id, organization_id=ctx.organization_id)
        if (
            check is None
            or check.proposal_id != proposal.id
            or check.candidate_hash != _proposal_digest(proposal)
        ):
            raise refused_field("check_id", "Check this change on its agents before applying it")
        if check.status != CheckStatus.DONE.value or check.verdict in (
            None,
            CheckVerdict.NO_BETTER.value,
        ):
            raise refused_field("check_id", "This change's check does not allow applying it")
        return check

    async def test_set(self, ctx: AuthContext, skill_id: UUID) -> DatasetRead:
        """The skill's own test questions.

        Raises:
            NotFoundError: It has none yet.
            AuthorizationError: It has them, in a dataset the caller may not open -
                said apart, so nobody is told to write a set that exists.
        """
        skill = await self.versions.skill_for(ctx, skill_id, Perm.SKILLS_VIEW)
        dataset = await self._test_set(ctx, skill)
        if dataset is None:
            raise NotFoundError(
                message="This skill has no test questions yet", details={"skill_id": skill.id}
            )
        if not await accessible_ids(
            self.db, ctx, [dataset], Perm.DATASETS_VIEW, resource_type=DATASET
        ):
            raise AuthorizationError(
                message="This skill's test questions are in a dataset you may not open",
                details={"reason": "test_set_hidden", "skill_id": skill.id},
            )
        return await self.datasets.read(ctx, dataset.id)

    async def _add_evidence(
        self, ctx: AuthContext, skill: Skill, dataset_id: UUID, *, window_days: int
    ) -> None:
        """Add the questions of recent answers that loaded the skill, as test questions.

        A rated-up answer is kept as the reference, any other as the counter-example
        - an answer a person rated down or that failed is the one not to give. Each
        question is asked once: an answer a person rated outranks one that only
        failed, and of two opposite ratings one stands, so one agent's good answer
        and another's bad one never make the same question both ways.
        """
        from app.services.authoring_evidence import EvidenceService

        pack = await EvidenceService(self.db).for_skill(ctx, skill.id, window_days=window_days)
        answers = await conversation_repo.last_answers_of_runs(
            self.db, [run.run_id for run in pack.runs], organization_id=ctx.organization_id
        )
        ranked = sorted(
            (run for run in pack.runs if run.run_id in answers),
            key=lambda run: run.rating == 0,
        )
        answer_as: dict[UUID, AnswerAs] = {
            answers[run.run_id]: "reference_answer" if run.rating > 0 else "counter_example"
            for run in ranked
        }
        if answer_as:
            await self.datasets.add_from_messages(
                ctx,
                dataset_id,
                list(answer_as),
                answer_as=answer_as,
                limit=TEST_SET_FROM_EVIDENCE,
                one_per_question=True,
            )

    async def create_test_set(
        self, ctx: AuthContext, skill_id: UUID, data: SkillTestSetStart
    ) -> DatasetRead:
        """Give the skill its test questions, empty or from recent answers that loaded it.

        The set is named after the skill, numbered when a dataset already has the name -
        a set a deleted skill of the same name left behind, say.

        Raises:
            AuthorizationError: The caller may not create and configure a dataset.
            AlreadyExistsError: The skill has its test questions already.
            BadRequestError: Every name the set could take is taken.
        """
        skill = await self.versions.skill_for(ctx, skill_id, Perm.SKILLS_EDIT)
        # Even an empty set configures reference scoring on the new dataset.
        for permission in (Perm.DATASETS_CREATE, Perm.DATASETS_EDIT):
            if not PrincipalService.holds(ctx, permission):
                raise AuthorizationError(
                    message="Creating a skill's test set requires permission to create and edit datasets",
                    details={"permission": permission.value},
                )
        if await self._test_set(ctx, skill) is not None:
            raise AlreadyExistsError(
                message="This skill has its test questions already", details={"skill_id": skill.id}
            )
        created = await self.datasets.create(
            ctx,
            DatasetCreate(
                name=await self._test_set_name(ctx, skill),
                description=f"Questions every agent using '{skill.name}' is checked on.",
                # Every question is held out: the set measures a change, and nothing
                # learns from it.
                improvement_holdout_share=Decimal(1),
            ),
            skill_id=skill.id,
        )
        # The questions' answers are graded as an agent's test set's are, by the
        # default judge, since no one agent's model is the one to avoid.
        created = await ScoringService(self.db).judge_by_reference(ctx, created.id, None)
        if data.from_evidence:
            await self._add_evidence(ctx, skill, created.id, window_days=data.window_days)
            dataset = await self.datasets.get(ctx, created.id, perm=Perm.DATASETS_EDIT)
            return await self.datasets.describe(ctx, dataset)
        return created

    async def _test_set_name(self, ctx: AuthContext, skill: Skill) -> str:
        base = f"{skill.name} · test questions"
        for attempt in range(1, _NAME_TRIES + 1):
            name = base if attempt == 1 else f"{base} ({attempt})"
            if await dataset_repo.get_by_name(self.db, name, organization_id=ctx.organization_id):
                continue
            return name
        raise BadRequestError(
            message="Every name for this skill's test questions is taken. Rename one of them.",
            details={"skill_id": skill.id},
        )


_NAME_TRIES = 10
"""Names a skill's test questions may take, numbered after the first, before giving up."""

_HELPED = frozenset({AgentState.BETTER.value, AgentState.CRITERIA_BETTER.value})


def result_hash(check: SkillCheck, rows: Sequence[SkillCheckAgent]) -> str:
    """A fingerprint of a check's verdict and every agent's judged result, whoever reads it.

    A person's review of a case judges the check's agents again in place, keeping
    the check's id, so the id alone does not say what was measured.
    """
    agents = [
        {
            "agent_id": row.agent_id,
            "state": row.state,
            "unknown_reason": row.unknown_reason,
            "fixed": row.fixed,
            "broken": row.broken,
            "held_out": row.held_out,
            "fixed_confirmed": row.fixed_confirmed,
            "regressions_confirmed": row.regressions_confirmed,
            "noisy": row.noisy,
            "stages": row.stages,
            "criteria": row.criteria,
            "families": row.families,
        }
        for row in sorted(rows, key=lambda row: str(row.agent_id))
    ]
    measured = {"verdict": check.verdict, "agents": agents}
    canonical = json.dumps(measured, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _chosen_for_fork(
    rows: Sequence[SkillCheckAgent], agent_ids: Sequence[UUID] | None
) -> list[SkillCheckAgent]:
    """The check's agents a fork moves: the ones it helped, unless the person picked.

    One reading the skill through a specialist is moved in its Builder, never here.
    """
    if agent_ids is None:
        return [row for row in rows if row.state in _HELPED and not row.via_specialist]
    by_agent = {row.agent_id: row for row in rows}
    picked = list(dict.fromkeys(agent_ids))
    if unknown := [agent_id for agent_id in picked if agent_id not in by_agent]:
        raise refused_field("agent_ids", "Pick agents this check asked", agent_ids=unknown)
    if via := [agent_id for agent_id in picked if by_agent[agent_id].via_specialist]:
        raise refused_field(
            "agent_ids",
            "An agent reading the skill through a specialist moves in its Builder",
            agent_ids=via,
        )
    return [by_agent[agent_id] for agent_id in picked]


_SKIPPED_FOR = {
    "no_scorer": UnknownReason.UNSCORABLE,
    "all_evidence": UnknownReason.ALL_EVIDENCE,
    "only_anonymised": UnknownReason.NO_QUESTIONS,
}
"""The refusals of one stage's questions that skip the stage instead of the whole check."""


def _skipped(refused: BadRequestError) -> UnknownReason | None:
    return _SKIPPED_FOR.get(str((refused.details or {}).get("reason")))


def _own_unasked(row: SkillCheckAgent) -> bool:
    """Whether the agent's own questions were planned after the skill's and never asked,
    other than by a quick check that stopped at the skill's regression.

    A thorough check plans the dataset without a version, so the dataset's id says it
    was planned as much as a version does.
    """
    return (
        row.skill_set_run_id is not None
        and (row.dataset_id is not None or row.dataset_version is not None)
        and row.dataset_run_id is None
        and row.sample != SampleKind.OWN_NOT_ASKED.value
    )


_MEASURED = frozenset(
    {UnknownReason.INCONCLUSIVE, UnknownReason.TOO_FEW_QUESTIONS, UnknownReason.OWN_NOT_ASKED}
)
"""Reasons a check reaches from the stages it measured, rather than a stage left unfinished."""


def _unfinished_reason(row: SkillCheckAgent) -> UnknownReason:
    """Why a stage of this row did not finish, as judging it the first time recorded it.

    A row already unknown for an unfinished stage keeps that reason when judged again;
    one judged worse kept none, and reads as failed.
    """
    if row.state == AgentState.UNKNOWN.value and row.unknown_reason is not None:
        return UnknownReason(row.unknown_reason)
    return UnknownReason.FAILED


def _rejudged(row: SkillCheckAgent, eval_run_ids: Collection[UUID]) -> bool:
    """Whether a verdict on one of these runs changes what this agent's row says."""
    if not {row.skill_set_run_id, row.dataset_run_id} & set(eval_run_ids):
        return False
    state = AgentState(row.state)
    if state is AgentState.UNKNOWN:
        # A stage the row was judged on is stored with its counts; one ended unjudged has none.
        return bool(row.stages) or (
            row.unknown_reason is not None and UnknownReason(row.unknown_reason) in _MEASURED
        )
    return state.settled


def _run_of(row: SkillCheckAgent, kind: StageKind) -> UUID | None:
    return row.skill_set_run_id if kind == "skill_set" else row.dataset_run_id


def _own_kind(check: SkillCheck) -> StageKind:
    """What asking the agent's own questions is in this check: all of them, or a sample."""
    return "dataset" if check.mode == CheckMode.THOROUGH.value else "dataset_sample"


def _stage_comparison(comparison: EvalComparisonRead) -> rules.StageComparison:
    """One stage's held-out questions compared, the minimum left to the agent's pool."""
    mine, theirs = comparison.candidate_summary, comparison.baseline_summary
    return rules.StageComparison(
        comparable=comparison.baseline is not None and comparison.verdict != "invalid",
        gradable_holdout=comparison.compared
        if comparison.gradable_holdout is None
        else comparison.gradable_holdout,
        incomplete=mine.incomplete + (theirs.incomplete if theirs else 0),
        ungraded=mine.ungraded + (theirs.ungraded if theirs else 0),
        crashed=mine.crashed + (theirs.crashed if theirs else 0),
        regressions_confirmed=comparison.regressions_confirmed,
        fixed_confirmed=comparison.fixed_confirmed,
        regressions_unconfirmed=comparison.regressions_unconfirmed,
        fixed_unconfirmed=comparison.fixed_unconfirmed,
        compared=comparison.compared,
        candidate_pass_rate=mine.pass_rate,
        baseline_pass_rate=None if theirs is None else theirs.pass_rate,
        criteria=tuple(CriterionMove(**move.model_dump()) for move in comparison.criteria),
        families=tuple(family_move(move) for move in comparison.families),
    )


def _per_agent(users: Sequence[LineAgent]) -> list[LineAgent]:
    """One reader per agent: its own binding, else the first specialist that reads the skill.

    A check measures an agent - its eval answers through the agent and every
    specialist it defines at once - so an agent and its specialist reading the same
    line are one agent to check, not two.
    """
    chosen: dict[UUID, LineAgent] = {}
    for user in users:
        held = chosen.get(user.agent.id)
        if held is None or (held.via_specialist is not None and user.via_specialist is None):
            chosen[user.agent.id] = user
    return list(chosen.values())


def _update_start(data: SkillUpdateCheck) -> SkillCheckStart:
    """The start `_plan` reads for a pinned update: only its mode; the text is main's."""
    return SkillCheckStart.model_construct(
        fork_id=None, candidate=None, proposal_id=None, mode=data.mode
    )


def _refuse_update(check: SkillCheck) -> None:
    if check.agent_id is not None:
        raise BadRequestError(
            message="A pinned agent's update is accepted by moving the agent to main",
            details={"check_id": check.id, "agent_id": check.agent_id},
        )


def _from_text(text: CandidateText) -> Candidate:
    return Candidate(text.description, text.content, manifest_metadata=text.manifest_metadata)


def _candidate_of(check: SkillCheck) -> Candidate:
    files = check.candidate_resources
    return Candidate(
        check.candidate_description,
        check.candidate_content,
        None
        if files is None
        else tuple(
            SkillBodyFile(
                name=name,
                description=item.get("description"),
                content=item["content"],
                encoding=TypeAdapter(ResourceEncoding).validate_python(
                    item.get("encoding", "utf8")
                ),
            )
            for name, item in sorted(files.items())
        ),
        # Checks created before frontmatter snapshots existed had no metadata.
        # Bind that empty snapshot explicitly rather than inherit a newer live skill.
        manifest_metadata=check.candidate_manifest_metadata or {},
    )


def _resources_json(
    served: tuple[SkillBodyFile, ...],
) -> dict[str, dict[str, str | None]]:
    return {
        item.name: {
            "description": item.description,
            "content": item.content,
            **({"encoding": item.encoding} if item.encoding != "utf8" else {}),
        }
        for item in served
    }


def _request(stage: Stage, agent_version: int) -> EvalRunRequest:
    return EvalRunRequest(
        dataset_id=stage.dataset.id,
        dataset_version=stage.version,
        version=agent_version,
        baseline_version=agent_version,
        paired_baseline=True,
        case_ids=stage.case_ids,
    )


def _sampled(item: Planned) -> list[UUID] | None:
    return next((stage.case_ids for stage in item.stages if stage.kind != "skill_set"), None)


def _kept(dataset: Dataset | None, holdout: Mapping[UUID, Collection[UUID]]) -> list[UUID] | None:
    """The questions of `dataset` a session keeps aside, or `None` to ask them all."""
    if dataset is None or dataset.id not in holdout:
        return None
    return sorted(holdout[dataset.id], key=str)


def _own_dataset(item: Planned) -> UUID | None:
    return next((stage.dataset.id for stage in item.stages if stage.kind != "skill_set"), None)


def _own_dataset_version(item: Planned) -> int | None:
    return next((stage.version for stage in item.stages if stage.kind != "skill_set"), None)


def _next_stage(
    row: SkillCheckAgent, mode: CheckMode
) -> tuple[UUID, StageKind, list[UUID] | None, int | None] | None:
    """The agent's own questions, once its skill-set stage is behind it - the version
    planned at the start, which is what the check sampled and priced."""
    if row.dataset_id is None or row.skill_set_run_id is None:
        return None
    kind: StageKind = "dataset_sample" if mode is CheckMode.QUICK else "dataset"
    return row.dataset_id, kind, row.sample_case_ids, row.dataset_version


def _priced(agents: Sequence[Planned]) -> tuple[Decimal, Decimal]:
    counted = [item for item in agents if item.unknown is None]
    return (
        rules.total(item.expected for item in counted),
        rules.total(item.at_most for item in counted),
    )


def _line_ref(fork: SkillFork | None) -> LineRef:
    return (
        LineRef(fork_id=None, name="main")
        if fork is None
        else LineRef(fork_id=fork.id, name=fork.name)
    )


def _source_of(check: SkillCheck) -> SkillVersionSource:
    return (
        SkillVersionSource.IMPROVE
        if check.source == CheckSource.SESSION.value
        else SkillVersionSource.EDIT
    )
