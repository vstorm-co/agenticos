"""Data access for the authoring assistant's requests, proposals and evidence."""

import dataclasses
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import ColumnElement, and_, case, exists, func, or_, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.authoring import (
    AuthoringRequest,
    AuthoringStatus,
    BatchStatus,
    HunkStatus,
    SpecProposalBatch,
    SpecProposalHunk,
)
from app.db.models.conversation import Message
from app.db.models.conversation_member import ConversationMember
from app.db.models.message_rating import MessageRating
from app.db.models.run_outcome import RunOutcomeReport
from app.db.models.skill import Skill
from app.db.models.skill_proposal import ProposalStatus, SkillProposal
from app.db.models.skill_usage import RunSkillUse
from app.repositories import run_outcome as run_outcome_repo
from app.repositories import skill_usage as skill_usage_repo
from app.repositories.agent_run import served_runs
from app.repositories.conversation_member import sources_visible
from app.repositories.dataset import room_sources_visible
from app.repositories.organization import rooms_allowed

if TYPE_CHECKING:
    from app.db.models.case_score import CaseScore
    from app.db.models.dataset import Dataset, DatasetCase
    from app.db.models.eval_run import EvalRunArm, EvalRunCase
    from app.schemas.authoring import AuthoringFailure


async def create_request(
    db: AsyncSession,
    *,
    organization_id: UUID,
    kind: str,
    target: str,
    agent_id: UUID | None,
    skill_id: UUID | None,
    context_id: UUID | None = None,
    created_by_user_id: UUID | None,
    created_by_api_key_id: UUID | None = None,
    estimate_usd: Decimal,
    window_days: int,
    excluded_message_ids: Sequence[UUID] = (),
    improvement_run_id: UUID | None = None,
    improver_agent_id: UUID | None = None,
    skill_improvement_run_id: UUID | None = None,
    helper_settings: dict[str, JsonValue] | None = None,
) -> AuthoringRequest:
    request = AuthoringRequest(
        helper_settings=helper_settings or {},
        organization_id=organization_id,
        kind=kind,
        improver_agent_id=improver_agent_id,
        improvement_run_id=improvement_run_id,
        skill_improvement_run_id=skill_improvement_run_id,
        target=target,
        agent_id=agent_id,
        skill_id=skill_id,
        context_id=context_id,
        created_by_user_id=created_by_user_id,
        created_by_api_key_id=created_by_api_key_id,
        status=AuthoringStatus.QUEUED.value,
        estimate_usd=estimate_usd,
        window_days=window_days,
        excluded_message_ids=list(excluded_message_ids),
        evidence={},
    )
    db.add(request)
    await db.flush()
    await db.refresh(request)
    return request


async def requests_of_improvement(
    db: AsyncSession, improvement_run_id: UUID, *, organization_id: UUID
) -> list[AuthoringRequest]:
    """The requests an Improve session's attempts made, newest first."""
    result = await db.execute(
        select(AuthoringRequest)
        .where(
            AuthoringRequest.organization_id == organization_id,
            AuthoringRequest.improvement_run_id == improvement_run_id,
        )
        .order_by(AuthoringRequest.created_at.desc(), AuthoringRequest.id)
    )
    return list(result.scalars().all())


async def get_request(
    db: AsyncSession, request_id: UUID, *, organization_id: UUID
) -> AuthoringRequest | None:
    result = await db.execute(
        select(AuthoringRequest).where(
            AuthoringRequest.id == request_id,
            AuthoringRequest.organization_id == organization_id,
        )
    )
    return result.scalar_one_or_none()


async def list_requests(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID | None = None,
    skill_id: UUID | None = None,
    context_id: UUID | None = None,
    limit: int = 10,
    sessions: bool = True,
    reader_id: UUID | None = None,
) -> list[AuthoringRequest]:
    """The latest requests on one agent, skill or context file, newest first.

    `sessions=False` leaves out the steps of a skill's Improve sessions, which are
    read through the session.
    """
    statement = select(AuthoringRequest).where(
        AuthoringRequest.organization_id == organization_id,
        sources_visible(AuthoringRequest.source_room_ids, organization_id, reader_id),
    )
    if not sessions:
        statement = statement.where(AuthoringRequest.skill_improvement_run_id.is_(None))
    if agent_id is not None:
        statement = statement.where(AuthoringRequest.agent_id == agent_id)
    if skill_id is not None:
        statement = statement.where(AuthoringRequest.skill_id == skill_id)
    if context_id is not None:
        statement = statement.where(AuthoringRequest.context_id == context_id)
    result = await db.execute(statement.order_by(AuthoringRequest.created_at.desc()).limit(limit))
    return list(result.scalars().all())


async def update_request(
    db: AsyncSession, *, request: AuthoringRequest, values: dict[str, Any]
) -> AuthoringRequest:
    for field, value in values.items():
        setattr(request, field, value)
    await db.flush()
    await db.refresh(request)
    return request


async def fail_unfinished(
    db: AsyncSession,
    request_id: UUID,
    *,
    organization_id: UUID,
    error: str,
    error_code: AuthoringFailure,
    now: datetime,
) -> bool:
    """Fail a request still queued or running. `False` when it had already ended, which keeps its outcome.

    Raises:
        DBAPIError: Another transaction holds the request - a worker still at
            it keeps its row locked for the whole request. Refused at once
            rather than waited on, so the caller can try again later instead
            of stalling behind a run that may last an hour.
    """
    await db.execute(
        select(AuthoringRequest.id)
        .where(
            AuthoringRequest.id == request_id,
            AuthoringRequest.organization_id == organization_id,
        )
        .with_for_update(nowait=True)
    )
    result = await db.execute(
        update(AuthoringRequest)
        .where(
            AuthoringRequest.id == request_id,
            AuthoringRequest.organization_id == organization_id,
            AuthoringRequest.status.in_(
                (AuthoringStatus.QUEUED.value, AuthoringStatus.RUNNING.value)
            ),
        )
        .values(
            status=AuthoringStatus.FAILED.value,
            error=error,
            error_code=error_code,
            error_params=None,
            finished_at=now,
        )
        .returning(AuthoringRequest.id)
    )
    return result.scalar_one_or_none() is not None


async def get_batch(
    db: AsyncSession, batch_id: UUID, *, organization_id: UUID, lock: bool = False
) -> SpecProposalBatch | None:
    """One batch. `lock` holds its row until the transaction ends.

    A decision locks the batch before it touches a hunk, and supersession updates
    the same row, so the two serialize: an Accept in flight either commits
    before a newer request closes the batch, or sees it closed and refuses.
    """
    statement = select(SpecProposalBatch).where(
        SpecProposalBatch.id == batch_id,
        SpecProposalBatch.organization_id == organization_id,
    )
    if lock:
        statement = statement.with_for_update()
    result = await db.execute(statement)
    return result.scalar_one_or_none()


async def get_open_batch(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID, lock: bool = False
) -> SpecProposalBatch | None:
    statement = select(SpecProposalBatch).where(
        SpecProposalBatch.organization_id == organization_id,
        SpecProposalBatch.agent_id == agent_id,
        SpecProposalBatch.status == BatchStatus.OPEN.value,
    )
    if lock:
        statement = statement.with_for_update()
    result = await db.execute(statement)
    return result.scalar_one_or_none()


async def latest_batch(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID
) -> SpecProposalBatch | None:
    """The agent's newest batch a person has been shown.

    An improvement session's candidate stays out until the session makes it the
    open batch: until then its hunks are still being checked.
    """
    result = await db.execute(
        select(SpecProposalBatch)
        .where(
            SpecProposalBatch.organization_id == organization_id,
            SpecProposalBatch.agent_id == agent_id,
            SpecProposalBatch.status != BatchStatus.CANDIDATE.value,
        )
        .order_by(SpecProposalBatch.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def dismissed_since_publish(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID
) -> list[SpecProposalHunk]:
    """The agent's suggestions a person dismissed and no publish has closed on since.

    That is every dismissal in the open batch, and in any other batch created or
    decided after the agent's newest version; for an agent never published, every
    batch counts. A suggestion a check left out is marked dismissed with no
    decision time, and is not one a person made.
    """
    published_at = (
        select(AgentVersion.created_at)
        .where(AgentVersion.agent_id == agent_id, AgentVersion.organization_id == organization_id)
        .order_by(AgentVersion.version.desc())
        .limit(1)
        .scalar_subquery()
    )
    result = await db.execute(
        select(SpecProposalHunk)
        .join(SpecProposalBatch, SpecProposalBatch.id == SpecProposalHunk.batch_id)
        .where(
            SpecProposalBatch.organization_id == organization_id,
            SpecProposalBatch.agent_id == agent_id,
            SpecProposalHunk.organization_id == organization_id,
            SpecProposalHunk.status == HunkStatus.DISMISSED.value,
            SpecProposalHunk.decided_at.is_not(None),
            or_(
                published_at.is_(None),
                SpecProposalBatch.status == BatchStatus.OPEN.value,
                SpecProposalBatch.created_at > published_at,
                SpecProposalHunk.decided_at > published_at,
            ),
        )
        .order_by(SpecProposalHunk.decided_at)
    )
    return list(result.scalars().all())


async def create_batch(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    request_id: UUID | None,
    source_started_at: datetime,
    expected_effect: str,
    evidence_conversation_ids: Sequence[UUID],
    source_room_ids: Sequence[UUID | None] | None = None,
    improvement_run_id: UUID | None = None,
) -> SpecProposalBatch:
    batch = SpecProposalBatch(
        organization_id=organization_id,
        agent_id=agent_id,
        request_id=request_id,
        source_started_at=source_started_at,
        status=BatchStatus.CANDIDATE.value if improvement_run_id else BatchStatus.OPEN.value,
        improvement_run_id=improvement_run_id,
        expected_effect=expected_effect,
        evidence_conversation_ids=list(evidence_conversation_ids),
        source_room_ids=list(source_room_ids) if source_room_ids else None,
    )
    db.add(batch)
    await db.flush()
    await db.refresh(batch)
    return batch


async def create_skill_batch(
    db: AsyncSession,
    *,
    organization_id: UUID,
    skill_id: UUID,
    fork_id: UUID | None,
    base_skill_version_id: UUID,
    skill_improvement_run_id: UUID,
    request_id: UUID | None,
    source_started_at: datetime,
    expected_effect: str,
    evidence_conversation_ids: Sequence[UUID],
    source_room_ids: Sequence[UUID | None] | None = None,
) -> SpecProposalBatch:
    """A skill session's candidate: edits to one line's text, never an agent's open batch."""
    batch = SpecProposalBatch(
        organization_id=organization_id,
        skill_id=skill_id,
        fork_id=fork_id,
        base_skill_version_id=base_skill_version_id,
        skill_improvement_run_id=skill_improvement_run_id,
        request_id=request_id,
        source_started_at=source_started_at,
        status=BatchStatus.CANDIDATE.value,
        expected_effect=expected_effect,
        evidence_conversation_ids=list(evidence_conversation_ids),
        source_room_ids=list(source_room_ids) if source_room_ids else None,
    )
    db.add(batch)
    await db.flush()
    await db.refresh(batch)
    return batch


async def update_batch(
    db: AsyncSession, *, batch: SpecProposalBatch, values: dict[str, Any]
) -> SpecProposalBatch:
    for field, value in values.items():
        setattr(batch, field, value)
    await db.flush()
    await db.refresh(batch)
    return batch


async def append_check_run(
    db: AsyncSession, *, organization_id: UUID, batch: SpecProposalBatch, run_id: UUID
) -> SpecProposalBatch:
    """Add a check's eval run to a batch in one statement, so checks started together all land."""
    await db.execute(
        update(SpecProposalBatch)
        .where(
            SpecProposalBatch.id == batch.id,
            SpecProposalBatch.organization_id == organization_id,
        )
        .values(check_eval_run_ids=func.array_append(SpecProposalBatch.check_eval_run_ids, run_id))
    )
    await db.flush()
    await db.refresh(batch)
    return batch


async def close_batch(
    db: AsyncSession, *, batch: SpecProposalBatch, status: BatchStatus
) -> SpecProposalBatch:
    return await update_batch(
        db, batch=batch, values={"status": status.value, "closed_at": datetime.now(UTC)}
    )


async def add_hunks(
    db: AsyncSession, *, organization_id: UUID, batch_id: UUID, hunks: Sequence[dict[str, Any]]
) -> list[SpecProposalHunk]:
    """Append hunks to a batch, after any it already holds."""
    result = await db.execute(
        select(func.coalesce(func.max(SpecProposalHunk.position), -1)).where(
            SpecProposalHunk.batch_id == batch_id,
            SpecProposalHunk.organization_id == organization_id,
        )
    )
    start = int(result.scalar_one()) + 1
    rows = [
        SpecProposalHunk(
            organization_id=organization_id,
            batch_id=batch_id,
            position=start + index,
            status=HunkStatus.PENDING.value,
            **values,
        )
        for index, values in enumerate(hunks)
    ]
    db.add_all(rows)
    await db.flush()
    for row in rows:
        await db.refresh(row)
    return rows


async def list_hunks(
    db: AsyncSession, *, organization_id: UUID, batch_id: UUID
) -> list[SpecProposalHunk]:
    result = await db.execute(
        select(SpecProposalHunk)
        .where(
            SpecProposalHunk.batch_id == batch_id,
            SpecProposalHunk.organization_id == organization_id,
        )
        .order_by(SpecProposalHunk.position)
    )
    return list(result.scalars().all())


async def get_hunk(
    db: AsyncSession, hunk_id: UUID, *, organization_id: UUID
) -> SpecProposalHunk | None:
    result = await db.execute(
        select(SpecProposalHunk)
        .where(
            SpecProposalHunk.id == hunk_id,
            SpecProposalHunk.organization_id == organization_id,
        )
        # A decision is a bulk UPDATE, which leaves an already loaded row stale.
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def decide_hunk(
    db: AsyncSession,
    *,
    organization_id: UUID,
    hunk_id: UUID,
    expected: HunkStatus,
    status: HunkStatus,
    decided_by: UUID | None,
    values: dict[str, Any] | None = None,
) -> SpecProposalHunk | None:
    """Move a hunk from `expected` to `status`, or nothing when it is no longer `expected`.

    A compare-and-set: of two reviewers accepting and dismissing one hunk at the
    same moment, exactly one finds it pending. The other gets `None`.
    """
    decided_at = None if status is HunkStatus.PENDING else datetime.now(UTC)
    result = await db.execute(
        update(SpecProposalHunk)
        .where(
            SpecProposalHunk.id == hunk_id,
            SpecProposalHunk.organization_id == organization_id,
            SpecProposalHunk.status == expected.value,
        )
        .values(
            status=status.value,
            decided_by_user_id=None if status is HunkStatus.PENDING else decided_by,
            decided_at=decided_at,
            **(values or {}),
        )
        .returning(SpecProposalHunk.id)
    )
    if result.scalar_one_or_none() is None:
        return None
    return await get_hunk(db, hunk_id, organization_id=organization_id)


async def pending_counts(
    db: AsyncSession, *, organization_id: UUID, agent_ids: Sequence[UUID]
) -> dict[UUID, dict[str, int]]:
    """Pending hunks in each agent's open batch, by kind."""
    if not agent_ids:
        return {}
    result = await db.execute(
        select(SpecProposalBatch.agent_id, SpecProposalHunk.kind, func.count())
        .join(SpecProposalHunk, SpecProposalHunk.batch_id == SpecProposalBatch.id)
        .where(
            SpecProposalBatch.organization_id == organization_id,
            SpecProposalBatch.agent_id.in_(agent_ids),
            SpecProposalBatch.status == BatchStatus.OPEN.value,
            SpecProposalHunk.status == HunkStatus.PENDING.value,
        )
        .group_by(SpecProposalBatch.agent_id, SpecProposalHunk.kind)
    )
    counts: dict[UUID, dict[str, int]] = {}
    for agent_id, kind, count in result.all():
        assert agent_id is not None, "filtered on agent_id"
        counts.setdefault(agent_id, {})[kind] = int(count)
    return counts


async def agents_with_pending(
    db: AsyncSession, *, organization_id: UUID, reader_id: UUID | None = None
) -> list[tuple[Agent, dict[str, int]]]:
    """Every agent whose open batch still has pending hunks, with the count by kind."""
    result = await db.execute(
        select(Agent, SpecProposalHunk.kind, func.count())
        .join(SpecProposalBatch, SpecProposalBatch.agent_id == Agent.id)
        .join(SpecProposalHunk, SpecProposalHunk.batch_id == SpecProposalBatch.id)
        .where(
            SpecProposalBatch.organization_id == organization_id,
            sources_visible(SpecProposalBatch.source_room_ids, organization_id, reader_id),
            SpecProposalBatch.status == BatchStatus.OPEN.value,
            SpecProposalHunk.status == HunkStatus.PENDING.value,
        )
        .group_by(Agent.id, SpecProposalHunk.kind)
        .order_by(Agent.name)
    )
    rows: dict[UUID, tuple[Agent, dict[str, int]]] = {}
    for agent, kind, count in result.all():
        rows.setdefault(agent.id, (agent, {}))[1][kind] = int(count)
    return list(rows.values())


def _assistant_pending(organization_id: UUID, reader_id: UUID | None) -> list[ColumnElement[bool]]:
    return [
        SkillProposal.organization_id == organization_id,
        SkillProposal.status == ProposalStatus.PENDING.value,
        SkillProposal.authoring_request_id.is_not(None),
        sources_visible(SkillProposal.source_room_ids, organization_id, reader_id),
    ]


async def skills_with_pending(
    db: AsyncSession, *, organization_id: UUID, reader_id: UUID | None = None
) -> list[tuple[Skill, int]]:
    """Every skill with changes the assistant proposed and nobody decided, and how many."""
    result = await db.execute(
        select(Skill, func.count())
        .join(SkillProposal, SkillProposal.skill_id == Skill.id)
        .where(*_assistant_pending(organization_id, reader_id))
        .group_by(Skill.id)
        .order_by(Skill.name)
    )
    return [(skill, int(count)) for skill, count in result.all()]


async def count_pending_new_skills(
    db: AsyncSession, *, organization_id: UUID, reader_id: UUID | None = None
) -> int:
    """Skills the assistant proposed writing from nothing that nobody has decided yet."""
    result = await db.execute(
        select(func.count())
        .select_from(SkillProposal)
        .where(*_assistant_pending(organization_id, reader_id), SkillProposal.skill_id.is_(None))
    )
    return int(result.scalar_one())


@dataclass(frozen=True)
class EvidenceRun:
    """One run the assistant may read, and what its readers said about it.

    Attributes:
        run: The run.
        rating: -1 when any answer of the run was rated down or a `bad` outcome
            was reported for it, 1 when rated up or reported `good` and never
            either down, 0 otherwise.
        comments: The comments left with its down-ratings, and its `bad` outcomes.
        commenters: Who left them, and who reported an outcome note.
    """

    run: AgentRun
    rating: int
    comments: list[str]
    commenters: list[UUID] = dataclasses.field(default_factory=list)


async def evidence_runs(
    db: AsyncSession,
    *,
    organization_id: UUID,
    reader_id: UUID | None = None,
    agent_id: UUID | None = None,
    agent_ids: Sequence[UUID] | None = None,
    skill_id: UUID | None = None,
    skill_versions: Collection[UUID] | None = None,
    skill_readers: Collection[UUID] | None = None,
    skill_agent_ids: Collection[UUID] | None = None,
    excluded_message_ids: Sequence[UUID] = (),
    since: datetime,
    only_run_ids: Sequence[UUID] | None = None,
    limit: int,
) -> list[EvidenceRun]:
    """The runs most worth reading, rated-down first.

    Down-rated runs with a comment, then other down-rated runs, then failures,
    then up-rated runs as the contrast, newest first within each; unrated runs
    that succeeded are not evidence of anything. `agent_id` narrows the runs to
    one agent's, `agent_ids` to several agents' - those binding a context file -
    and `skill_id` to those that used that skill, by their own agent or by an
    agent they delegated to, as `run_skill_uses` recorded it; `skill_versions`
    narrows that to uses of those versions, `skill_readers` to uses by those
    agents, and `skill_agent_ids` to runs in which no other agent used it. A run that only named the skill's workspace
    folder counts here too, and its reader says it is probable.
    `excluded_message_ids` leaves out the runs that gave those answers.

    An outcome reported after the run counts as a rating would: `bad` as a
    down-rating whose comment names the outcome, `good` as an up-rating.
    """
    verdict = case(
        (RunOutcomeReport.verdict == "bad", -1), (RunOutcomeReport.verdict == "good", 1), else_=0
    )
    has_note = func.coalesce(RunOutcomeReport.note, "") != ""
    outcome = (
        select(
            RunOutcomeReport.run_id.label("run_id"),
            func.min(verdict).label("worst"),
            func.max(verdict).label("best"),
            func.array_remove(
                func.array_agg(
                    case(
                        (RunOutcomeReport.verdict == "bad", run_outcome_repo.bad_comment()),
                        else_=None,
                    )
                ),
                None,
            ).label("comments"),
            func.array_remove(
                func.array_agg(
                    case(
                        (
                            and_(RunOutcomeReport.verdict == "bad", has_note),
                            RunOutcomeReport.reported_by_user_id,
                        ),
                        else_=None,
                    )
                ),
                None,
            ).label("commenters"),
        )
        .where(RunOutcomeReport.organization_id == organization_id)
        .group_by(RunOutcomeReport.run_id)
        .subquery()
    )
    rating = (
        select(
            Message.run_id.label("run_id"),
            func.min(MessageRating.rating).label("worst"),
            func.max(MessageRating.rating).label("best"),
            func.array_remove(
                func.array_agg(
                    case(
                        (MessageRating.rating < 0, func.nullif(MessageRating.comment, "")),
                        else_=None,
                    )
                ),
                None,
            ).label("comments"),
            func.array_remove(
                func.array_agg(
                    case(
                        (
                            and_(
                                MessageRating.rating < 0,
                                func.nullif(MessageRating.comment, "").is_not(None),
                            ),
                            MessageRating.user_id,
                        ),
                        else_=None,
                    )
                ),
                None,
            ).label("commenters"),
        )
        .join(MessageRating, MessageRating.message_id == Message.id)
        .where(Message.run_id.is_not(None))
        .group_by(Message.run_id)
        .subquery()
    )
    worst = func.least(func.coalesce(rating.c.worst, 0), func.coalesce(outcome.c.worst, 0))
    best = func.greatest(func.coalesce(rating.c.best, 0), func.coalesce(outcome.c.best, 0))
    # array_cat keeps the other side when one is NULL.
    comments = func.array_cat(rating.c.comments, outcome.c.comments)
    commenters = func.array_cat(rating.c.commenters, outcome.c.commenters)
    failed = AgentRun.status.in_(
        (RunStatus.FAILED.value, RunStatus.BUDGET_EXCEEDED.value, RunStatus.GUARDRAIL_BLOCKED.value)
    )
    rank = case(
        (and_(worst < 0, func.cardinality(comments) > 0), 0),
        (worst < 0, 1),
        (failed, 2),
        (best > 0, 3),
        else_=4,
    )
    statement = (
        select(AgentRun, worst, best, comments, commenters)
        .outerjoin(rating, rating.c.run_id == AgentRun.id)
        .outerjoin(outcome, outcome.c.run_id == AgentRun.id)
        .where(*served_runs(organization_id=organization_id, since=since))
        .where(
            or_(
                AgentRun.was_in_room.is_(False),
                exists().where(
                    ConversationMember.organization_id == organization_id,
                    ConversationMember.conversation_id == AgentRun.conversation_id,
                    ConversationMember.user_id == reader_id,
                    rooms_allowed(organization_id),
                ),
            )
        )
        .where(sources_visible(AgentRun.source_room_ids, organization_id, reader_id))
        .where(or_(worst < 0, failed, best > 0))
    )
    if agent_id is not None:
        statement = statement.where(AgentRun.agent_id == agent_id)
    if agent_ids is not None:
        statement = statement.where(AgentRun.agent_id.in_(list(agent_ids)))
    if excluded_message_ids:
        # NOT EXISTS, not NOT IN: a transcript whose run retention removed has no
        # run id, and one NULL in a NOT IN leaves no run at all.
        answered = exists().where(
            Message.run_id == AgentRun.id, Message.id.in_(list(excluded_message_ids))
        )
        statement = statement.where(~answered)
    if skill_id is not None:
        uses = select(RunSkillUse.id).where(
            RunSkillUse.run_id == AgentRun.id,
            RunSkillUse.skill_id == skill_id,
            or_(skill_usage_repo.used(), RunSkillUse.workspace_reads > 0),
        )
        if skill_versions is not None:
            uses = uses.where(RunSkillUse.skill_version_id.in_(list(skill_versions)))
        if skill_readers is not None:
            uses = uses.where(RunSkillUse.agent_id.in_(list(skill_readers)))
        statement = statement.where(uses.exists())
        if skill_agent_ids is not None:
            other = select(RunSkillUse.id).where(
                RunSkillUse.run_id == AgentRun.id,
                RunSkillUse.skill_id == skill_id,
                RunSkillUse.agent_id.not_in(list(skill_agent_ids)),
            )
            statement = statement.where(~other.exists())
    if only_run_ids is not None:
        statement = statement.where(AgentRun.id.in_(only_run_ids))
    result = await db.execute(statement.order_by(rank, AgentRun.started_at.desc()).limit(limit))
    rows: list[EvidenceRun] = []
    for run, worst_value, best_value, comments, commenters in result.all():
        value = -1 if worst_value < 0 else (1 if best_value > 0 else 0)
        rows.append(
            EvidenceRun(
                run=run,
                rating=value,
                comments=list(comments or []),
                commenters=list(commenters or []),
            )
        )
    return rows


async def batch_for_request(
    db: AsyncSession, request_id: UUID, *, organization_id: UUID
) -> SpecProposalBatch | None:
    result = await db.execute(
        select(SpecProposalBatch).where(
            SpecProposalBatch.request_id == request_id,
            SpecProposalBatch.organization_id == organization_id,
        )
    )
    return result.scalar_one_or_none()


async def split_candidate(
    db: AsyncSession,
    *,
    batch: SpecProposalBatch,
    hunks: Sequence[SpecProposalHunk],
) -> SpecProposalBatch:
    """Keep changes that must be measured separately in another private candidate.

    The source request still names its original batch. The split is attributed
    through the shared improvement run, so lookup by request remains unique.
    """
    assert batch.agent_id is not None, "only an agent session's candidate is split"
    separate = await create_batch(
        db,
        organization_id=batch.organization_id,
        agent_id=batch.agent_id,
        request_id=None,
        source_started_at=batch.source_started_at,
        expected_effect=batch.expected_effect,
        evidence_conversation_ids=batch.evidence_conversation_ids,
        source_room_ids=batch.source_room_ids,
        improvement_run_id=batch.improvement_run_id,
    )
    for position, hunk in enumerate(hunks):
        hunk.batch_id = separate.id
        hunk.position = position
    await db.flush()
    return separate


@dataclass(frozen=True)
class EvidenceInputs:
    inputs: list[str]
    run_ids: set[UUID]
    truncated: bool


async def evidence_inputs(
    db: AsyncSession,
    *,
    organization_id: UUID,
    run_ids: Sequence[UUID],
    conversation_ids: Sequence[UUID],
    limit: int = 2_000,
) -> EvidenceInputs:
    """Inputs behind a proposal, including legacy requests that kept only conversations.

    New requests keep the exact run identities the model read. The conversation
    fallback is bounded and reports truncation so a comparison can refuse an
    incomplete exclusion set instead of accidentally learning its test.
    """
    from app.db.models.conversation import Conversation
    from app.db.models.dataset import DatasetCase
    from app.db.models.eval_run import EvalRunCase

    identities = set(run_ids)
    if not identities and conversation_ids:
        identities.update(
            await db.scalars(
                select(AgentRun.id).where(
                    AgentRun.organization_id == organization_id,
                    AgentRun.conversation_id.in_(conversation_ids),
                )
            )
        )
    chat = list(
        await db.scalars(
            select(Message.content)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                Conversation.organization_id == organization_id,
                Message.role == "user",
                or_(
                    Message.run_id.in_(identities),
                    Message.conversation_id.in_(conversation_ids if not run_ids else ()),
                ),
            )
            .limit(limit + 1)
        )
    )
    train = list(
        await db.scalars(
            select(DatasetCase.input)
            .join(EvalRunCase, EvalRunCase.case_revision_id == DatasetCase.id)
            .where(
                DatasetCase.organization_id == organization_id,
                EvalRunCase.agent_run_id.in_(identities),
            )
            .limit(limit + 1)
        )
    )
    return EvidenceInputs(
        inputs=[*chat, *train][:limit], run_ids=identities, truncated=len(chat) + len(train) > limit
    )


@dataclass(frozen=True)
class TrainAnswer:
    run: AgentRun
    case: DatasetCase
    score: CaseScore | None
    attempt: EvalRunCase
    arm: EvalRunArm


async def evaluated_datasets(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID, since: datetime
) -> list[Dataset]:
    from app.db.models.dataset import Dataset
    from app.db.models.eval_run import EvalRun

    rows = await db.scalars(
        select(Dataset)
        .join(EvalRun, EvalRun.dataset_id == Dataset.id)
        .where(
            Dataset.organization_id == organization_id,
            EvalRun.organization_id == organization_id,
            EvalRun.agent_id == agent_id,
            EvalRun.created_at >= since,
            EvalRun.status == "completed",
        )
        .distinct()
        .order_by(Dataset.id)
        .limit(50)
    )
    return list(rows)


async def train_answers(
    db: AsyncSession,
    *,
    organization_id: UUID,
    reader_id: UUID | None = None,
    agent_id: UUID,
    dataset_ids: Sequence[UUID],
    since: datetime,
    until: datetime | None = None,
    limit: int = 200,
    dataset_version: int | None = None,
    case_ids: Sequence[UUID] | None = None,
) -> list[TrainAnswer]:
    """Only current, non-erased training revisions; holdout content never enters this result.

    Only answers the agent itself gave, as a version or its draft: a spec an
    improvement attempt proposed is not what the agent is, and one that was
    rejected never becomes it. So a check of a proposal gives only its baseline's
    answers - its candidate ran the proposed change, a suggested spec or a skill or
    context file body - and a knowledge check gives none: its baseline is an
    attempt's projected candidate.

    `case_ids` are an improvement attempt's own learning questions, in place of the
    dataset's stored partition. `until` leaves out runs from that moment on.
    """
    from app.db.models.case_score import CaseScore
    from app.db.models.dataset import DatasetCase
    from app.db.models.eval_run import EvalRun, EvalRunArm, EvalRunCase

    if not dataset_ids:
        return []
    rows = await db.execute(
        select(AgentRun, DatasetCase, CaseScore, EvalRunCase, EvalRunArm)
        .join(EvalRunCase, EvalRunCase.agent_run_id == AgentRun.id)
        .join(DatasetCase, DatasetCase.id == EvalRunCase.case_revision_id)
        .join(EvalRunArm, EvalRunArm.id == EvalRunCase.arm_id)
        .join(EvalRun, EvalRun.id == EvalRunCase.eval_run_id)
        .outerjoin(CaseScore, CaseScore.id == EvalRunCase.case_score_id)
        .where(
            AgentRun.organization_id == organization_id,
            EvalRun.organization_id == organization_id,
            DatasetCase.organization_id == organization_id,
            DatasetCase.dataset_id.in_(dataset_ids),
            room_sources_visible(organization_id, reader_id),
            DatasetCase.improvement_partition == "train"
            if case_ids is None
            else DatasetCase.case_id.in_(case_ids),
            DatasetCase.anonymised_at.is_(None),
            (
                DatasetCase.removed_in.is_(None)
                if dataset_version is None
                else and_(
                    DatasetCase.added_in <= dataset_version,
                    or_(DatasetCase.removed_in.is_(None), DatasetCase.removed_in > dataset_version),
                )
            ),
            EvalRun.agent_id == agent_id,
            EvalRun.status == "completed",
            EvalRun.created_at >= since,
            EvalRun.created_at < until if until is not None else true(),
            or_(
                and_(EvalRun.proposal_check.is_(None), EvalRunArm.role == "candidate"),
                and_(
                    EvalRun.proposal_check.is_not(None),
                    EvalRun.proposal_check["knowledge"].astext.is_(None),
                    EvalRunArm.role == "baseline",
                ),
            ),
            EvalRunArm.source != "explicit",
            EvalRunCase.attempt == 0,
        )
        .order_by(EvalRun.created_at.desc(), EvalRunCase.position, EvalRunCase.id)
        .limit(limit)
    )
    return [TrainAnswer(run, case, score, attempt, arm) for run, case, score, attempt, arm in rows]


async def improvement_has_applied_changes(
    db: AsyncSession, *, organization_id: UUID, run_id: UUID
) -> bool:
    return bool(
        await db.scalar(
            select(SpecProposalHunk.id)
            .join(SpecProposalBatch, SpecProposalBatch.id == SpecProposalHunk.batch_id)
            .where(
                SpecProposalBatch.organization_id == organization_id,
                SpecProposalBatch.improvement_run_id == run_id,
                SpecProposalHunk.organization_id == organization_id,
                SpecProposalHunk.status == HunkStatus.ACCEPTED.value,
            )
            .limit(1)
        )
    )


async def dismiss_improvement_batches(
    db: AsyncSession, *, organization_id: UUID, run_id: UUID
) -> None:
    """Discard pending proposals of this session, leaving other batches and applied hunks alone."""
    batches = select(SpecProposalBatch.id).where(
        SpecProposalBatch.organization_id == organization_id,
        SpecProposalBatch.improvement_run_id == run_id,
        SpecProposalBatch.status.in_([BatchStatus.OPEN.value, BatchStatus.CANDIDATE.value]),
    )
    await db.execute(
        update(SpecProposalHunk)
        .where(
            SpecProposalHunk.organization_id == organization_id,
            SpecProposalHunk.batch_id.in_(batches),
            SpecProposalHunk.status == HunkStatus.PENDING.value,
        )
        .values(status=HunkStatus.DISMISSED.value)
    )
    await db.execute(
        update(SpecProposalBatch)
        .where(SpecProposalBatch.id.in_(batches))
        .values(status=BatchStatus.SUPERSEDED.value)
    )
    await db.flush()
