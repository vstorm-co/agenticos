"""Agent run and approval repositories (PostgreSQL async)."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, NamedTuple, cast
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    Select,
    Text,
    and_,
    case,
    false,
    func,
    literal,
    literal_column,
    null,
    or_,
    select,
    true,
    tuple_,
    type_coerce,
)
from sqlalchemy import (
    cast as sql_cast,
)
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, defer
from sqlalchemy.orm.attributes import flag_modified

from app.db.models.agent import Agent, AgentKind, AgentVersion
from app.db.models.agent_exposure import AgentExposure
from app.db.models.agent_run import (
    CHANNEL_SURFACES,
    KIND_OF_SURFACE,
    AgentRun,
    ApprovalDecidedVia,
    ApprovalStatus,
    PartialReason,
    PlatformWorkKind,
    ProactiveWork,
    RunKind,
    RunOrder,
    RunRating,
    RunSource,
    RunStatus,
    RunSurface,
    ToolApproval,
)
from app.db.models.authoring import AuthoringRequest
from app.db.models.background_job import BackgroundJob
from app.db.models.case_generation import CaseGeneration
from app.db.models.case_key_draft import CaseKeyDraft
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.db.models.group import Group, GroupMember
from app.db.models.intercepted_tool_call import InterceptedToolCall
from app.db.models.key_coverage_report import KeyCoverageReport
from app.db.models.knowledge_gap import (
    KnowledgeGapClassification,
    KnowledgeGapEvalClassification,
    KnowledgeGapTopic,
)
from app.db.models.message_rating import MessageRating
from app.db.models.organization_secret import OrganizationSecret
from app.db.models.system_agent_profile import DAILY_BRIEFING
from app.db.models.user import User
from app.db.models.voice_call import VoiceCall
from app.repositories.background_job import ACTIVE_STATUSES
from app.repositories.conversation import (
    mark_run_messages_refused,
    rooms_quoted_in,
    visible_to_run_reviewer,
)
from app.repositories.conversation_member import sources_visible
from app.repositories.organization import rooms_allowed


async def create_run(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    agent_version_id: UUID | None,
    user_id: UUID | None,
    conversation_id: UUID | None,
    was_in_room: bool = False,
    source_room_ids: tuple[UUID | None, ...] = (),
    surface: str,
    model_label: str | None,
    started_at: datetime,
    exposure_id: UUID | None = None,
    environment_id: UUID | None = None,
    provider: str | None = None,
    secret_id: UUID | None = None,
    parent_run_id: UUID | None = None,
    subagent_task_id: str | None = None,
    channel_identity_id: UUID | None = None,
    initiated_by_publisher_fallback: bool = False,
    runs_as_agent: bool = False,
    modality: str = "text",
    is_test: bool = False,
    test_spec: dict[str, Any] | None = None,
    text_to_speech_defaults: dict[str, str | bool | None] | None = None,
    key_scopes: list[str] | None = None,
    improvement_run_id: UUID | None = None,
    skill_uses_recorded: bool | None = None,
    system_role: str | None = None,
    trigger_id: UUID | None = None,
    routine_origin_id: UUID | None = None,
    routine_kind: str = "trigger",
    routine_policy: dict[str, object] | None = None,
    routine_activation_at: datetime | None = None,
    run_id: UUID | None = None,
) -> AgentRun:
    run = AgentRun(
        id=run_id or uuid4(),
        trigger_id=trigger_id,
        routine_origin_id=routine_origin_id or trigger_id,
        routine_kind=routine_kind,
        routine_policy=routine_policy,
        routine_activation_at=routine_activation_at,
        key_scopes=key_scopes,
        improvement_run_id=improvement_run_id,
        system_role=system_role,
        organization_id=organization_id,
        agent_id=agent_id,
        agent_version_id=agent_version_id,
        is_test=is_test,
        test_spec=test_spec,
        text_to_speech_defaults=text_to_speech_defaults,
        user_id=user_id,
        initiated_by_publisher_fallback=initiated_by_publisher_fallback,
        runs_as_agent=runs_as_agent,
        conversation_id=conversation_id,
        was_in_room=was_in_room,
        source_room_ids=list(source_room_ids) or None,
        channel_identity_id=channel_identity_id,
        exposure_id=exposure_id,
        environment_id=environment_id,
        surface=surface,
        modality=modality,
        model_label=model_label,
        provider=provider,
        secret_id=secret_id,
        parent_run_id=parent_run_id,
        subagent_task_id=subagent_task_id,
        status=RunStatus.RUNNING.value,
        started_at=started_at,
        # Null until its terminal write records the skills it used: a run that
        # dies before then is unknown, not one that used none. `null()`, because a
        # plain None gives way to the column's default.
        skill_uses_recorded=null() if skill_uses_recorded is None else skill_uses_recorded,
    )
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run


async def set_text_to_speech_defaults(
    db: AsyncSession, *, run: AgentRun, defaults: dict[str, str | bool | None]
) -> None:
    """Pin the shared speech destination before an inheriting delegate can use it."""
    run.text_to_speech_defaults = defaults
    await db.flush()


# Count the uncompressed JSONB representation, including every delegate, even
# while a resume is running. A terminal finish clears the reservation.
CODE_CHECKPOINT_PRINCIPAL_BYTES = 8_000_000
CODE_CHECKPOINT_ORGANIZATION_BYTES = 32_000_000


async def code_checkpoint_capacity(
    db: AsyncSession, *, run: AgentRun, requested_bytes: int
) -> bool:
    """Reserve capacity until the caller stores its checkpoint and commits.

    Principal then organization is the common lock order across all workers.
    The caller must write the run in this transaction, before releasing locks.
    """
    if run.user_id is not None:
        await db.execute(
            select(
                func.pg_advisory_xact_lock(
                    func.hashtextextended(f"code-checkpoint:user:{run.user_id}", 0)
                )
            )
        )
    await db.execute(
        select(
            func.pg_advisory_xact_lock(
                func.hashtextextended(f"code-checkpoint:org:{run.organization_id}", 0)
            )
        )
    )
    size = func.coalesce(
        func.octet_length(sql_cast(AgentRun.paused_state["code_checkpoints"], Text)), 0
    )
    others = AgentRun.id != run.id
    organization_bytes = await db.scalar(
        select(func.coalesce(func.sum(size, type_=BigInteger), 0)).where(
            others, AgentRun.organization_id == run.organization_id
        )
    )
    assert organization_bytes is not None
    if organization_bytes + requested_bytes > CODE_CHECKPOINT_ORGANIZATION_BYTES:
        return False
    if run.user_id is not None:
        principal_bytes = await db.scalar(
            select(func.coalesce(func.sum(size, type_=BigInteger), 0)).where(
                others, AgentRun.user_id == run.user_id
            )
        )
        assert principal_bytes is not None
        if principal_bytes + requested_bytes > CODE_CHECKPOINT_PRINCIPAL_BYTES:
            return False
    return True


async def finish_run(
    db: AsyncSession,
    *,
    run: AgentRun,
    status: str,
    input_tokens: int,
    output_tokens: int,
    cost_usd: Decimal,
    cost_is_partial: bool,
    ended_at: datetime,
    error: str | None = None,
    partial_reason: PartialReason | None = None,
    logfire_trace_id: str | None = None,
    logfire_project_url: str | None = None,
    paused_state: dict[str, Any] | None = None,
    tool_args_repaired: int | None = None,
    held_back_calls: int = 0,
    cache_read_tokens: int | None = None,
    cache_write_tokens: int | None = None,
    cache_busts: int = 0,
    cache_expiries: int = 0,
    cache_missed_tokens: int = 0,
) -> AgentRun:
    run.status = status
    run.input_tokens = input_tokens
    run.output_tokens = output_tokens
    # Left alone by a caller that passes none - a path that ran no model and
    # carries the totals over - rather than zeroed under them.
    if cache_read_tokens is not None:
        run.cache_read_tokens = cache_read_tokens
    if cache_write_tokens is not None:
        run.cache_write_tokens = cache_write_tokens
    run.cost_usd = cost_usd
    run.cost_is_partial = cost_is_partial
    # Written even when null: a resumed run is finished once per segment, and a
    # segment that is not partial must not keep the reason of an earlier one.
    run.partial_reason = None if partial_reason is None else partial_reason.value
    # Left alone by a path that ran no model - an approval that expired - so it
    # does not wipe what the run's earlier segments counted.
    if tool_args_repaired is not None:
        run.tool_args_repaired = tool_args_repaired
    run.ended_at = ended_at
    run.error = error
    # Written even when unchanged in memory: another writer may have set it since
    # the run was loaded - the voice sweep's error on a call whose teardown was
    # still finishing - and an unchanged attribute is left out of the UPDATE.
    flag_modified(run, "error")
    # Written on every finish, not only when parking: a run that ended must not
    # keep the state it was parked with, or it can be resumed a second time.
    run.paused_state = paused_state
    # Added, not set: a run parked on an approval is finished once per stretch
    # it runs, each with a recorder of its own.
    run.cache_busts += cache_busts
    run.held_back_calls += held_back_calls
    run.cache_expiries += cache_expiries
    run.cache_missed_tokens += cache_missed_tokens
    if logfire_trace_id is not None:
        run.logfire_trace_id = logfire_trace_id
        # NULL identifies legacy rows, before we captured the destination.
        run.logfire_project_url = logfire_project_url or ""
    db.add(run)
    await db.flush()
    # The rows already written; see `Message.guardrail_refused` for why on the row.
    if status == RunStatus.GUARDRAIL_BLOCKED.value:
        await mark_run_messages_refused(db, run_id=run.id)
    await db.refresh(run)
    return run


async def mark_found_nothing(db: AsyncSession, *, run: AgentRun) -> None:
    """Record that a finished check of a watch had nothing for anybody."""
    run.found_nothing = True
    await db.flush()


async def set_error(db: AsyncSession, *, run: AgentRun, error: str) -> AgentRun:
    """Note why a run that ended is of no use to its caller, beside what it did."""
    run.error = error
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run


async def record_delegated_run(
    db: AsyncSession,
    *,
    run_id: UUID,
    organization_id: UUID,
    agent_id: UUID,
    agent_version_id: UUID,
    parent_run_id: UUID,
    subagent_task_id: str,
    user_id: UUID | None,
    initiated_by_publisher_fallback: bool,
    workflow_started_by_person: bool | None,
    is_test: bool,
    channel_identity_id: UUID | None,
    conversation_id: UUID | None,
    exposure_id: UUID | None,
    surface: str,
    model_label: str | None,
    provider: str | None,
    secret_id: UUID | None,
    status: str,
    input_tokens: int,
    output_tokens: int,
    cost_usd: Decimal,
    cost_is_partial: bool,
    started_at: datetime,
    ended_at: datetime,
    error: str | None = None,
    partial_reason: PartialReason | None = None,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    cache_busts: int = 0,
    cache_expiries: int = 0,
    cache_missed_tokens: int = 0,
    runs_as_agent: bool = False,
    was_in_room: bool = False,
    source_room_ids: Sequence[UUID | None] = (),
) -> AgentRun:
    """Write a delegated run that is already over, in one insert.

    A delegation is reported to the runner *finished*: it has a status, a cost and
    both ends of its window before any row exists. So it is written complete
    rather than opened with `create_run` and closed with `finish_run` - a
    `running` row that no process is running, even for the length of one
    transaction, is a state the run history would have to explain.

    `run_id` is supplied rather than defaulted, because the id is handed to the
    parent's model as the delegation's identity while the run is still going and
    the row is written after it ends. See
    `AgentRunnerService._delegation_recorder` for why the write waits.

    `environment_id` is deliberately absent: that column says which environment
    resolved the version this run answered with, and a delegate's version comes
    from a pin.
    """
    run = AgentRun(
        id=run_id,
        organization_id=organization_id,
        agent_id=agent_id,
        agent_version_id=agent_version_id,
        parent_run_id=parent_run_id,
        subagent_task_id=subagent_task_id,
        was_in_room=was_in_room,
        source_room_ids=list(source_room_ids) or None,
        user_id=user_id,
        initiated_by_publisher_fallback=initiated_by_publisher_fallback,
        workflow_started_by_person=workflow_started_by_person,
        is_test=is_test,
        runs_as_agent=runs_as_agent,
        channel_identity_id=channel_identity_id,
        conversation_id=conversation_id,
        exposure_id=exposure_id,
        surface=surface,
        model_label=model_label,
        provider=provider,
        secret_id=secret_id,
        status=status,
        input_tokens=input_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens,
        cache_busts=cache_busts,
        cache_expiries=cache_expiries,
        cache_missed_tokens=cache_missed_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        cost_is_partial=cost_is_partial,
        partial_reason=None if partial_reason is None else partial_reason.value,
        started_at=started_at,
        ended_at=ended_at,
        error=error,
    )
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run


async def get_run(
    db: AsyncSession, run_id: UUID, *, organization_id: UUID, for_update: bool = False
) -> AgentRun | None:
    statement = select(AgentRun).where(
        AgentRun.id == run_id, AgentRun.organization_id == organization_id
    )
    if for_update:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(statement)
    return result.scalar_one_or_none()


async def failures(
    db: AsyncSession, run_ids: Collection[UUID], *, organization_id: UUID
) -> dict[UUID, str]:
    """The error each of these runs failed with, for the ones that failed."""
    if not run_ids:
        return {}
    result = await db.execute(
        select(AgentRun.id, AgentRun.error).where(
            AgentRun.id.in_(list(run_ids)),
            AgentRun.organization_id == organization_id,
            AgentRun.status == RunStatus.FAILED.value,
        )
    )
    return {run_id: error or "failed" for run_id, error in result.tuples()}


async def mark_undelivered(
    db: AsyncSession, *, run_id: UUID, organization_id: UUID, reason: str | None
) -> None:
    """Say why a run's answer has not reached its chat, or clear the reason with `None`.

    Scoped to the organization, and `updated_at` is set to itself so the column's
    `onupdate` does not fire: the reason is not a transition of the run.
    """
    await db.execute(
        sql_update(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.organization_id == organization_id)
        .values(undelivered_reason=reason, updated_at=AgentRun.updated_at)
    )


async def latest_run_for_conversation(
    db: AsyncSession, conversation_id: UUID, *, organization_id: UUID
) -> AgentRun | None:
    """The most recently created run logged to a conversation, or None.

    A scheduled trigger appends every fire to one conversation, so this is how
    :meth:`app.services.agent_trigger.AgentTriggerService.fire` recovers the run a
    provider error recorded but never handed back: `_run` commits the failed row
    and re-raises, so `execute` returns nothing to stamp `last_run_id` against.

    Top-level runs only. A delegated child is recorded with its parent's
    `conversation_id` in the same transaction, so it shares the parent's
    `created_at` - the Postgres transaction timestamp - and could win the
    `created_at DESC` tie. The fire is always a top-level run, so `parent_run_id
    IS NULL` keeps `last_run_id` off a delegation.
    """
    result = await db.execute(
        select(AgentRun)
        .where(
            AgentRun.conversation_id == conversation_id,
            AgentRun.organization_id == organization_id,
            AgentRun.parent_run_id.is_(None),
            AgentRun.surface != RunSurface.FOLLOW_UPS.value,
        )
        .order_by(AgentRun.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def latest_parked_run_for_conversation(
    db: AsyncSession, *, conversation_id: UUID, organization_id: UUID
) -> AgentRun | None:
    """Find a top-level parked run even if its trigger's completion link was never saved."""
    result = await db.execute(
        select(AgentRun)
        .where(
            AgentRun.conversation_id == conversation_id,
            AgentRun.organization_id == organization_id,
            AgentRun.parent_run_id.is_(None),
            AgentRun.status.in_(
                (RunStatus.AWAITING_APPROVAL.value, RunStatus.AWAITING_ANSWER.value)
            ),
        )
        .order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def has_running_in_conversation(
    db: AsyncSession, *, organization_id: UUID, conversation_id: UUID, excluding: UUID | None = None
) -> bool:
    """Whether an executing turn can still write this conversation's files."""
    query = select(AgentRun.id).where(
        AgentRun.organization_id == organization_id,
        AgentRun.conversation_id == conversation_id,
        AgentRun.status == "running",
    )
    if excluding is not None:
        query = query.where(AgentRun.id != excluding)
    return (await db.scalar(query.limit(1))) is not None


async def neighbor_run_ids(db: AsyncSession, run: AgentRun) -> tuple[UUID | None, UUID | None]:
    """The runs either side of this one in its own conversation, by start time.

    How a run detail walks to its neighbours without going back to the list.
    Same conversation, not the agent's whole history: the detail view shows the
    run inside its thread, so stepping forward must stay in that thread - it
    used to jump to whatever the agent did next in some other conversation,
    which read as the timeline silently changing subject under the arrows. The
    order is `(started_at, id)`, the id breaking ties the same way `list_runs`
    pages: a fan-out starts several runs in the same instant, and without the
    tiebreak two of them would each claim the other as both neighbours.

    And the walk is level-locked. A delegated run shares its parent's
    `conversation_id`, so a thread-wide walk from a top-level run would step
    through the parent's own children - rows the default listing (which
    excludes delegations) never showed, making "next" land on a run the arrows'
    own list denies exists. A top-level run's neighbours are the other
    top-level runs of the thread; a delegated run's are its siblings under the
    same parent.

    Nor does it stop at the background work a list can leave out: follow-ups carry
    the conversation of the answer they come after, so every other step would be one
    of them.

    A run that never started sits outside every timeline, and one with no
    conversation has no thread to walk - both answer no neighbours at all.
    """
    if run.started_at is None or run.conversation_id is None:
        return None, None
    position = tuple_(AgentRun.started_at, AgentRun.id)
    anchor = tuple_(literal(run.started_at), literal(run.id))
    same_level = (
        AgentRun.parent_run_id.is_(None)
        if run.parent_run_id is None
        else AgentRun.parent_run_id == run.parent_run_id
    )
    base = select(AgentRun.id).where(
        AgentRun.organization_id == run.organization_id,
        AgentRun.conversation_id == run.conversation_id,
        same_level,
        AgentRun.started_at.is_not(None),
        ~background_work(),
    )
    prev_id = (
        await db.execute(
            base.where(position < anchor)
            .order_by(AgentRun.started_at.desc(), AgentRun.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    next_id = (
        await db.execute(
            base.where(position > anchor)
            .order_by(AgentRun.started_at.asc(), AgentRun.id.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return prev_id, next_id


async def claim_parked_run(
    db: AsyncSession, run_id: UUID, *, organization_id: UUID
) -> AgentRun | None:
    """Read a run and hold its row for the rest of the transaction.

    Resuming replays a side-effecting tool call, so two requests arriving
    together - a double-clicked Approve - must not both replay it. The second
    waits here and then finds the run no longer parked. Refresh the identity
    map too: answering a question may have already loaded the run before Stop
    committed in another session.
    """
    result = await db.execute(
        select(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.organization_id == organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def mark_running(db: AsyncSession, *, run: AgentRun) -> AgentRun:
    """Take a parked run out of the queue before replaying it.

    `ended_at` is cleared as part of the transition: the park wrote one, and
    since the row is committed `running` before the replay's model call (#12),
    leaving it in place would publish a run that is both running and ended -
    duration queries count every non-null `ended_at`, and the UI would show the
    pre-approval segment's span for the whole replay. The terminal write sets
    it again.
    """
    run.status = RunStatus.RUNNING.value
    run.ended_at = None
    run.error = None
    # The next park starts unannounced.
    run.chat_notice_sent_at = None
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run


async def note_still_waiting(db: AsyncSession, *, run: AgentRun, reason: str) -> AgentRun:
    """Record why a parked run did not continue, leaving it parked."""
    run.error = reason
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run


async def keep_paused_state(
    db: AsyncSession, *, run: AgentRun, paused_state: dict[str, Any]
) -> AgentRun:
    """Persist accepted question results while the run remains parked."""
    run.paused_state = paused_state
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run


async def record_chat_notice(db: AsyncSession, *, run: AgentRun, at: datetime) -> AgentRun:
    """Remember that the run's chat was told this park could not continue."""
    run.chat_notice_sent_at = at
    db.add(run)
    await db.flush()
    await db.refresh(run)
    return run


@dataclass(frozen=True)
class RunFilters:
    """How run history is narrowed, as one value rather than nine parameters.

    Grouped because these travel together the whole way - a route builds them
    from query parameters, a service passes them through, the repository turns
    each into a `WHERE` - and threading nine optional arguments through three
    layers is how one of them ends up applied to the page and not to the count.
    That is not hypothetical: the count and the list are two queries here, and
    every filter has to reach both or `total` describes a different set from the
    rows under it.

    Attributes:
        statuses: Any of these, not all - `failed` and `budget_exceeded`
            together is the "show me the problems" query, and they are separate
            statuses on purpose.
        surface: Where the run came from, or a `ProactiveWork` for one kind of
            the work that shares the `proactive` surface.
        exclude_surface: Where it did not come from - the eval traffic,
            which outnumbers people by a hundred cases a run.
        include_background: `False` leaves out what the platform does on its own
            to look after people (`background_work`).
        user_id: Who it ran as, which is not always who asked - a widget's runs
            carry the widget owner's id, because the visitor is anonymous.
        group_id: Any of the people who are in this group today, by the same rule.
        started_from: Inclusive lower bound on `started_at`.
        started_to: Inclusive upper bound on `started_at`.
        environment_id: Which named environment resolved the version. A
            delegated run never has one - its version comes from a pin - so a
            list narrowed to an environment cannot contain delegations, which is
            why the surface has to say so rather than leave a reader to notice.
        exposure_id: Which binding admitted the run. Null for the dashboard, the
            playground and the API.
        agent_version_id: The frozen spec that answered. The version strip's
            "show me the runs behind this number".
        rated: Only runs somebody rated that way. `down` is the highest-signal
            queue this platform has - the answers real people said were wrong -
            and until `messages.run_id` existed there was no way to ask a run
            whether it earned one.
        conversation_id: The thread the run ran inside.
        trigger_id: One scheduled/event routine, across independent execution
            chats and legacy shared history, including its admission-time origin.
        model_label: The model as the run itself recorded it. Compared as the
            stored string rather than resolved through the catalog: the column
            is what a run answered with, a profile it came from may since have
            been renamed or deleted, and the dashboard's model card counts these
            same strings - so "the runs behind this bar" is the same set on both
            screens.
        partial: `True` counts a completed run whose answer is only partial as a
            match. Beside `statuses` it adds those runs to them - the attention
            list is "failed, out of budget, or answered only in part" - and alone
            it selects only them. `False` takes those runs out of whatever the
            selection is, so `completed` with `False` is the clean completions.
            Unset, a `completed` status alone still includes them.
        modality: Typed runs (`text`) or calls (`voice`) (#54).
        one_row_per_call: Leave out the runs that continue a call after a
            reconnect, so a call reads as one row on its first run - what the
            Activity list asks for (#54). Every other filter and the sort then
            read that first run alone: a continuation's own status, model or
            cost neither surfaces the call under a filter nor moves it in a
            sort, and the whole call's seconds and cost are the row's
            `voice_chain`. Off by default, and off for the CSV export: a
            continuation's run is still money spent, and an export that dropped
            it would not add up to the bill.
        is_test: Only test runs - the Builder's panel, and a workflow step tried
            on its cases - or only real ones. Unset lists both.
        source: Conversations, the ones a person started themselves, an agent
            answering evals, a platform agent's own work, or platform work - see
            `RunSource`.
        platform_work_kind: Only the platform work that was this job.
    """

    statuses: Sequence[str] | None = None
    surface: str | None = None
    exclude_surface: str | None = None
    include_background: bool = True
    user_id: UUID | None = None
    group_id: UUID | None = None
    conversation_id: UUID | None = None
    trigger_id: UUID | None = None
    model_label: str | None = None
    started_from: datetime | None = None
    started_to: datetime | None = None
    environment_id: UUID | None = None
    exposure_id: UUID | None = None
    agent_version_id: UUID | None = None
    rated: RunRating | None = None
    modality: str | None = None
    one_row_per_call: bool = False
    is_test: bool | None = None
    source: RunSource | None = None
    platform_work_kind: PlatformWorkKind | None = None
    partial: bool | None = None

    def conditions(self) -> list[ColumnElement[bool]]:
        """One `WHERE` clause per filter that was actually set.

        Returned as a list rather than applied here, so the same set reaches the
        page query and the count query and cannot diverge between them.
        """
        clauses: list[ColumnElement[bool]] = []
        partial_answer = and_(
            AgentRun.status == RunStatus.COMPLETED.value, AgentRun.partial_reason.is_not(None)
        )
        if self.statuses and self.partial:
            clauses.append(or_(AgentRun.status.in_(list(self.statuses)), partial_answer))
        elif self.statuses:
            clauses.append(AgentRun.status.in_(list(self.statuses)))
        elif self.partial:
            clauses.append(partial_answer)
        if self.partial is False:
            clauses.append(~partial_answer)
        if self.surface is not None:
            column = AgentRun.surface_name if self.surface in ProactiveWork else AgentRun.surface
            clauses.append(column == self.surface)
        if self.exclude_surface is not None:
            clauses.append(AgentRun.surface != self.exclude_surface)
        if not self.include_background:
            clauses.append(~background_work())
        if self.user_id is not None:
            clauses.append(AgentRun.user_id == self.user_id)
        if self.group_id is not None:
            clauses.append(_of_group(self.group_id))
        if self.conversation_id is not None:
            clauses.append(AgentRun.conversation_id == self.conversation_id)
        if self.trigger_id is not None:
            clauses.append(
                or_(
                    AgentRun.trigger_id == self.trigger_id,
                    and_(
                        AgentRun.routine_kind == "trigger",
                        AgentRun.routine_origin_id == self.trigger_id,
                    ),
                )
            )
        if self.model_label is not None:
            clauses.append(AgentRun.model_label == self.model_label)
        if self.started_from is not None:
            clauses.append(AgentRun.started_at >= self.started_from)
        if self.started_to is not None:
            clauses.append(AgentRun.started_at <= self.started_to)
        if self.environment_id is not None:
            clauses.append(AgentRun.environment_id == self.environment_id)
        if self.exposure_id is not None:
            clauses.append(AgentRun.exposure_id == self.exposure_id)
        if self.agent_version_id is not None:
            clauses.append(AgentRun.agent_version_id == self.agent_version_id)
        if self.rated is not None:
            clauses.append(_was_rated(self.rated))
        if self.modality is not None:
            clauses.append(AgentRun.modality == self.modality)
        if self.one_row_per_call:
            clauses.append(
                ~select(VoiceCall.id)
                .where(VoiceCall.run_id == AgentRun.id, VoiceCall.resume_of.is_not(None))
                .exists()
            )
        if self.is_test is not None:
            clauses.append(AgentRun.is_test.is_(self.is_test))
        if self.source is not None:
            clauses.append(_from_source(self.source))
        if self.platform_work_kind is not None:
            clauses += [platform_work(), _platform_work_kind() == self.platform_work_kind.value]
        return clauses


def _of_group(group_id: UUID) -> ColumnElement[bool]:
    """Whether a run names somebody who is in the group today.

    Today and not when it ran: a person who joins brings their earlier runs, and one
    who leaves takes theirs away.
    """
    return AgentRun.user_id.in_(select(GroupMember.user_id).where(GroupMember.group_id == group_id))


def _from_source(source: RunSource) -> ColumnElement[bool]:
    platform_agent = AgentRun.agent_id.in_(
        select(Agent.id).where(Agent.kind != AgentKind.AGENT.value)
    )
    return {
        RunSource.CONVERSATION: and_(~measurement(), ~platform_work()),
        RunSource.PERSON: own_use(),
        RunSource.EVALUATION: and_(measurement(), ~platform_agent),
        RunSource.SYSTEM: platform_agent,
        RunSource.PLATFORM_WORK: platform_work(),
    }[source]


def _was_rated(rated: RunRating) -> ColumnElement[bool]:
    """Whether anybody rated a message this run produced that way.

    An `EXISTS` rather than a join, so a run whose answer three people disliked
    is one row here and not three - a join would multiply the page and the count
    by however many people happened to press the button.

    "Anybody", deliberately: a run one person liked and another disliked matches
    both filters, because both are true of it. Collapsing that into a single
    verdict per run would be inventing a consensus the rows do not record.

    This is what `messages.run_id` bought. A rating hangs off a message, and
    until a message named its run there was no way to ask a run whether it
    earned one.
    """
    sign = MessageRating.rating > 0 if rated is RunRating.UP else MessageRating.rating < 0
    return (
        select(MessageRating.id)
        .join(Message, Message.id == MessageRating.message_id)
        .where(Message.run_id == AgentRun.id, sign)
        .exists()
    )


def _duration_ms() -> ColumnElement[float]:
    """How long a run took, in milliseconds, computed in SQL.

    In SQL rather than in Python because sorting one page of twenty-five by
    duration is sorting the wrong set: the slowest run in a month is not
    reachable by ordering whichever rows the newest-first page happened to
    return. That is the gap between "p95 is 14.8s" on the dashboard and *those
    runs*.

    Null for a run with no `ended_at` - one still going, or parked on an
    approval. A null is not zero and must not be ordered as one; a still-running
    run's *age* is a different question, and one this column deliberately does
    not answer.
    """
    # `extract` is typed as producing an integer, and `epoch` produces fractional
    # seconds - a run of 1.4s is 1400ms and not 1000. The cast states the real
    # type rather than rounding the value to match the stub.
    return cast(
        "ColumnElement[float]",
        func.extract("epoch", AgentRun.ended_at - AgentRun.started_at) * 1000,
    )


def run_order_key(order_by: RunOrder) -> ColumnElement[Any]:
    """What a listing sorts by, null where a run has no answer yet.

    Cost and tokens need the null made rather than found - see `list_runs`.
    """
    if order_by is RunOrder.DURATION:
        return _duration_ms()
    if order_by is RunOrder.COST:
        return case((AgentRun.ended_at.is_(None), None), else_=AgentRun.cost_usd)
    if order_by is RunOrder.TOKENS:
        return case(
            (AgentRun.ended_at.is_(None), None),
            else_=AgentRun.input_tokens + AgentRun.output_tokens,
        )
    return type_coerce(AgentRun.started_at, AgentRun.started_at.type)


def feed_runs(organization_id: UUID, filters: RunFilters) -> Select[UUID]:
    """Ids of the runs an unnarrowed history lists: top level, one row per call."""
    return select(AgentRun.id).where(
        AgentRun.organization_id == organization_id,
        AgentRun.parent_run_id.is_(None),
        *filters.conditions(),
    )


async def runs_by_id(
    db: AsyncSession, *, organization_id: UUID, run_ids: Collection[UUID]
) -> dict[UUID, AgentRun]:
    """These runs as a listing reads them, without their paused state or test spec."""
    if not run_ids:
        return {}
    rows = await db.scalars(
        select(AgentRun)
        .where(AgentRun.organization_id == organization_id, AgentRun.id.in_(run_ids))
        .options(
            defer(AgentRun.paused_state, raiseload=True),
            defer(AgentRun.test_spec, raiseload=True),
        )
    )
    return {run.id: run for run in rows}


def _history(
    *,
    organization_id: UUID,
    agent_id: UUID | None,
    parent_run_id: UUID | None,
    include_delegations: bool,
    filters: RunFilters,
) -> list[ColumnElement[bool]]:
    """The rows one run history is about, whether they are listed, counted or left out."""
    clauses = [AgentRun.organization_id == organization_id]
    if agent_id is not None:
        clauses.append(AgentRun.agent_id == agent_id)
    if parent_run_id is not None:
        clauses.append(AgentRun.parent_run_id == parent_run_id)
    elif not include_delegations:
        clauses.append(AgentRun.parent_run_id.is_(None))
    return [*clauses, *filters.conditions()]


async def list_runs(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID | None = None,
    parent_run_id: UUID | None = None,
    include_delegations: bool = False,
    filters: RunFilters | None = None,
    order_by: RunOrder = RunOrder.STARTED_AT,
    descending: bool = True,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[AgentRun], int]:
    """Run history, newest first, and which kind of row it contains.

    Delegated rows are left out by default, which is the organization's
    question. Every run shares the parent's spend ledger, so a delegation's
    `cost_usd` is already inside its parent's; interleaved, the cost column
    invites a sum that double-counts every delegation, and the count beside it
    disagrees with a month-to-date figure that `sum_cost_since` correctly takes
    only from top-level rows. `total` counts what the page shows.

    `include_delegations` mirrors `sum_cost_since`, and for the same reason: a
    list narrowed to **one agent** is the per-agent question, where a delegate's
    rows are the only record of what it itself did. Without them an agent that
    only ever runs as somebody's delegate has an empty history next to a spend
    figure of forty dollars.

    `parent_run_id` asks the third question, "what did this run delegate", which
    is what `agent_runs_parent_run_id_idx` exists for and takes precedence over
    both: those rows are the delegations of one named run, so a surface can say
    whose they are rather than leaving a reader to guess which of four rows a
    person started.

    `filters` narrows both queries by the same conditions - see `RunFilters`,
    which exists so that "narrowed the page but not the count" is not a shape
    this function can be written in. `started_from` is also what makes the count
    reconcilable with a spend figure beside it: without a window, one reads all
    time and the other one calendar month, and the obvious comparison between
    them is wrong by however old the organization is.

    `filters.statuses` is a set rather than one value because
    `failed,budget_exceeded` - "what went wrong" - is the query somebody actually
    types, and two requests to ask it would page separately and interleave
    wrongly.

    `order_by` sorts in SQL, over the whole narrowed set rather than over a page.
    All four orders put nulls last in both directions, which is a decision
    rather than a default: a run with no `ended_at` has no duration and a run
    with no `started_at` has no place on a timeline, and either of them sorting
    as zero would put unfinished work at the top of "the slowest runs". Cost and
    tokens need the null made rather than found - those columns default to 0 and
    are written at finish, so without the `CASE` an ascending sort would crown a
    run still going as the cheapest and lightest in the organization.
    """
    rows = _history(
        organization_id=organization_id,
        agent_id=agent_id,
        parent_run_id=parent_run_id,
        include_delegations=include_delegations,
        filters=filters or RunFilters(),
    )
    # A parked run's `paused_state` is its whole message history, up to megabytes,
    # and `test_spec` a full spec. No listing shows either, and the desktop and
    # phone apps poll this for the reader's running runs.
    query = (
        select(AgentRun)
        .where(*rows)
        .options(
            defer(AgentRun.paused_state, raiseload=True),
            defer(AgentRun.test_spec, raiseload=True),
        )
    )
    count_query = select(func.count(AgentRun.id)).where(*rows)

    column = run_order_key(order_by)
    ordering = column.desc() if descending else column.asc()
    # `id` breaks ties, because neither sort column is unique: a fan-out starts
    # several runs in the same instant and `started_at` alone lets two rows swap
    # places between the page query and the next page's, so paging repeats or
    # skips one. `id` is the stable secondary key that makes the order total.
    query = query.order_by(ordering.nullslast(), AgentRun.id).offset(skip).limit(limit)
    items = list((await db.execute(query)).scalars().all())
    total = (await db.execute(count_query)).scalar() or 0
    return items, total


@dataclass(frozen=True)
class RunsLeftOut:
    """How many runs a list does not show, and what they cost.

    `partial_run_count` says how many of them could not be fully priced. Above zero, the
    cost is a floor.
    """

    run_count: int
    cost_usd: Decimal
    partial_run_count: int


async def background_left_out(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID | None = None,
    parent_run_id: UUID | None = None,
    include_delegations: bool = False,
    filters: RunFilters,
) -> RunsLeftOut:
    """What `include_background=False` keeps off the history `list_runs` reads with it.

    A sum over every row is safe here, delegated ones included: platform work never
    delegates, a watch's check among it, so no cost in it is inside another's.
    """
    rows = _history(
        organization_id=organization_id,
        agent_id=agent_id,
        parent_run_id=parent_run_id,
        include_delegations=include_delegations,
        filters=replace(filters, include_background=True),
    )
    result = await db.execute(
        select(
            func.count(AgentRun.id),
            func.coalesce(func.sum(AgentRun.cost_usd), 0),
            func.count(AgentRun.id).filter(AgentRun.cost_is_partial),
        ).where(*rows, background_work())
    )
    run_count, cost_usd, unpriced = result.one()
    return RunsLeftOut(run_count=run_count, cost_usd=Decimal(cost_usd), partial_run_count=unpriced)


async def down_rated_run_ids(
    db: AsyncSession, *, organization_id: UUID, run_ids: Sequence[UUID]
) -> set[UUID]:
    """Which of these runs produced an answer somebody rated down.

    The set behind the 👎 on a run history row, and it answers the same
    question `_was_rated(RunRating.DOWN)` does so a marked row is exactly a row
    the `rated=down` filter would return: a run matches when *anybody* rated a
    message it produced below zero. One query for the whole page rather than an
    `EXISTS` per row, because the marker is wanted for every row at once where
    the filter is asked of the set.

    `organization_id` bounds the query as defence in depth. The ids come from an
    already tenant-scoped listing, so this changes no result today; it keeps the
    marker safe if it is ever handed ids resolved somewhere else, the same
    boundary every read in this layer carries.
    """
    if not run_ids:
        return set()
    # `type_coerce` states what the join guarantees and the nullable column
    # cannot: a message joined to its run has a run.
    result = await db.execute(
        select(type_coerce(Message.run_id, PG_UUID(as_uuid=True)))
        .join(MessageRating, MessageRating.message_id == Message.id)
        .join(AgentRun, AgentRun.id == Message.run_id)
        .where(
            Message.run_id.in_(run_ids),
            AgentRun.organization_id == organization_id,
            MessageRating.rating < 0,
        )
        .distinct()
    )
    return {run_id for (run_id,) in result.all()}


@dataclass(frozen=True)
class RunOrigin:
    """Which platform agent a run was, and what it worked on, where a row says so.

    Each id is the one place its work is read: the Improve session (or, for an
    assistant request outside one, the agent it was about), the knowledge-gap
    topic it drafted or the knowledge base whose answers it read, the dataset it
    wrote cases for. The judge's eval run is not here - `case_links` has it.
    """

    kind: str
    agent_name: str
    agent_id: UUID | None = None
    improvement_id: UUID | None = None
    topic_id: UUID | None = None
    knowledge_base_id: UUID | None = None
    dataset_id: UUID | None = None


async def run_origins(
    db: AsyncSession, *, organization_id: UUID, run_ids: Sequence[UUID]
) -> dict[UUID, RunOrigin]:
    """The platform agents among these runs, each with what it worked on.

    A run of one of the organization's own agents has no origin and is absent.
    """
    if not run_ids:
        return {}
    platform = (
        await db.execute(
            select(AgentRun.id, Agent.kind, Agent.name)
            .join(Agent, Agent.id == AgentRun.agent_id)
            .where(
                AgentRun.id.in_(run_ids),
                AgentRun.organization_id == organization_id,
                Agent.kind != AgentKind.AGENT.value,
            )
        )
    ).all()
    found = {run_id: RunOrigin(kind=kind, agent_name=name) for run_id, kind, name in platform}
    if not found:
        return {}
    ids = list(found)
    requests = await db.execute(
        select(
            AuthoringRequest.run_ids, AuthoringRequest.agent_id, AuthoringRequest.improvement_run_id
        ).where(
            AuthoringRequest.organization_id == organization_id,
            AuthoringRequest.run_ids.overlap(ids),
        )
    )
    for request_runs, agent_id, improvement_id in requests.all():
        for run_id in set(request_runs) & found.keys():
            found[run_id] = replace(found[run_id], agent_id=agent_id, improvement_id=improvement_id)
    # `type_coerce` states what each `IN` guarantees and the nullable columns cannot.
    run_id_of = PG_UUID(as_uuid=True)
    topics = await db.execute(
        select(
            type_coerce(KnowledgeGapTopic.draft_run_id, run_id_of),
            KnowledgeGapTopic.id,
            KnowledgeGapTopic.knowledge_base_id,
        ).where(
            KnowledgeGapTopic.organization_id == organization_id,
            KnowledgeGapTopic.draft_run_id.in_(ids),
        )
    )
    for run_id, topic_id, knowledge_base_id in topics.all():
        found[run_id] = replace(
            found[run_id], topic_id=topic_id, knowledge_base_id=knowledge_base_id
        )
    classified = await db.execute(
        select(
            type_coerce(KnowledgeGapClassification.run_id, run_id_of),
            KnowledgeGapClassification.knowledge_base_id,
        )
        .where(
            KnowledgeGapClassification.organization_id == organization_id,
            KnowledgeGapClassification.run_id.in_(ids),
        )
        .distinct()
    )
    for run_id, knowledge_base_id in classified.all():
        found[run_id] = replace(found[run_id], knowledge_base_id=knowledge_base_id)
    classified_evals = await db.execute(
        select(
            type_coerce(KnowledgeGapEvalClassification.classifier_run_id, run_id_of),
            KnowledgeGapEvalClassification.knowledge_base_id,
        )
        .where(
            KnowledgeGapEvalClassification.organization_id == organization_id,
            KnowledgeGapEvalClassification.classifier_run_id.in_(ids),
        )
        .distinct()
    )
    for run_id, knowledge_base_id in classified_evals.all():
        found[run_id] = replace(found[run_id], knowledge_base_id=knowledge_base_id)
    generations = await db.execute(
        select(type_coerce(CaseGeneration.run_id, run_id_of), CaseGeneration.dataset_id).where(
            CaseGeneration.organization_id == organization_id,
            CaseGeneration.run_id.in_(ids),
        )
    )
    for run_id, dataset_id in generations.all():
        found[run_id] = replace(found[run_id], dataset_id=dataset_id)
    drafts = await db.execute(
        select(type_coerce(CaseKeyDraft.run_id, run_id_of), CaseKeyDraft.dataset_id).where(
            CaseKeyDraft.organization_id == organization_id,
            CaseKeyDraft.run_id.in_(ids),
        )
    )
    for run_id, dataset_id in drafts.all():
        found[run_id] = replace(found[run_id], dataset_id=dataset_id)
    reports = await db.execute(
        select(
            type_coerce(KeyCoverageReport.run_id, run_id_of), KeyCoverageReport.dataset_id
        ).where(
            KeyCoverageReport.organization_id == organization_id,
            KeyCoverageReport.run_id.in_(ids),
        )
    )
    for run_id, dataset_id in reports.all():
        found[run_id] = replace(found[run_id], dataset_id=dataset_id)
    return found


@dataclass(frozen=True)
class AskedQuestion:
    """A question somebody put to an agent, and whether its answer was rated down."""

    message_id: UUID
    conversation_id: UUID
    run_id: UUID
    content: str
    rated_down: bool
    comment: str | None
    askers: tuple[UUID, ...] = ()
    """Whose question an erasure counts it as: who typed it, who started the run
    (not a publisher standing in for a visitor), and who owns the thread when it
    is not a project's, which its members continue."""
    room_ids: tuple[UUID, ...] = ()
    """The rooms its text comes from: the one it was asked in, or whose task it is."""


async def questions_asked(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    limit: int,
    reader_id: UUID | None = None,
) -> list[AskedQuestion]:
    """The questions that started this agent's runs, rated-down answers first, then newest.

    A user turn carries no `agent_id` - only the agent's answer does - so a
    question is found through the run it started (`messages.run_id`). The tenant
    is held twice, on the run and on the conversation, so neither column alone
    decides whose text this returns. `comment` is the newest comment left with a
    thumbs-down on that run's answers.

    Production traffic only: a `measurement` run, and any run that ran isolated (it
    left intercepted tool calls), answered a test rather than a person, and a case
    drafted from it would test the agent on its own earlier test.
    """
    rated_down = (
        select(MessageRating.id)
        .join(Message, Message.id == MessageRating.message_id)
        .where(Message.run_id == AgentRun.id, MessageRating.rating < 0)
        .exists()
    )
    answer = aliased(Message)
    comment = (
        select(MessageRating.comment)
        .join(answer, answer.id == MessageRating.message_id)
        .where(
            answer.run_id == AgentRun.id,
            MessageRating.rating < 0,
            MessageRating.comment.is_not(None),
        )
        .order_by(MessageRating.created_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    result = await db.execute(
        select(
            Message.id,
            Message.conversation_id,
            AgentRun.id,
            Message.content,
            rated_down.label("rated_down"),
            comment.label("comment"),
            Conversation.kind,
            AgentRun.source_room_ids,
            Message.author_user_id,
            case((AgentRun.initiated_by_publisher_fallback.is_(False), AgentRun.user_id)),
            case((Conversation.project_id.is_(None), Conversation.user_id)),
        )
        .join(AgentRun, AgentRun.id == Message.run_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Message.role == "user",
            func.length(func.trim(Message.content)) > 0,
            AgentRun.agent_id == agent_id,
            AgentRun.organization_id == organization_id,
            ~measurement(),
            ~select(InterceptedToolCall.id)
            .where(InterceptedToolCall.run_id == AgentRun.id)
            .exists(),
            Conversation.organization_id == organization_id,
            sources_visible(AgentRun.source_room_ids, organization_id, reader_id),
            or_(
                Conversation.kind != "room",
                select(ConversationMember.conversation_id)
                .where(
                    ConversationMember.organization_id == organization_id,
                    ConversationMember.conversation_id == Conversation.id,
                    ConversationMember.user_id == reader_id,
                    rooms_allowed(organization_id),
                )
                .exists(),
            ),
        )
        .order_by(rated_down.desc(), Message.created_at.desc(), Message.id)
        .limit(limit)
    )
    return [
        AskedQuestion(
            message_id=message_id,
            conversation_id=conversation_id,
            run_id=run_id,
            content=content,
            rated_down=bool(down),
            comment=note,
            room_ids=tuple(
                room
                for room in (conversation_id if kind == "room" else None, *(rooms or ()))
                if room is not None
            ),
            askers=tuple(sorted({person for person in people if person is not None})),
        )
        for (
            message_id,
            conversation_id,
            run_id,
            content,
            down,
            note,
            kind,
            rooms,
            *people,
        ) in result.all()
    ]


@dataclass(frozen=True)
class RatedAnswer:
    """An agent's answer somebody rated, and how."""

    message_id: UUID
    conversation_id: UUID
    rated_down: bool
    """Rated down by anyone: one person's thumbs-down outweighs another's thumbs-up."""
    conversation_owner: UUID | None


async def rated_answers(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    since: datetime | None,
    limit: int,
    excluding: Collection[UUID] = (),
) -> list[RatedAnswer]:
    """This agent's rated answers, rated down first, then by the newest rating.

    `since` keeps the answers rated at or after it; `excluding` leaves out answers
    already taken, before the limit is applied. The traffic is what
    :func:`questions_asked` reads - production only, the tenant held on both the
    run and the conversation - for the reason it gives.
    """
    rated_down = func.bool_or(MessageRating.rating < 0)
    where = [
        Message.role == "assistant",
        AgentRun.agent_id == agent_id,
        AgentRun.organization_id == organization_id,
        ~measurement(),
        ~select(InterceptedToolCall.id).where(InterceptedToolCall.run_id == AgentRun.id).exists(),
        Conversation.organization_id == organization_id,
    ]
    if since is not None:
        where.append(MessageRating.created_at >= since)
    if excluding:
        where.append(Message.id.not_in(list(excluding)))
    result = await db.execute(
        select(Message.id, Message.conversation_id, rated_down, Conversation.user_id)
        .join(MessageRating, MessageRating.message_id == Message.id)
        .join(AgentRun, AgentRun.id == Message.run_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(*where)
        .group_by(Message.id, Message.conversation_id, Conversation.user_id)
        .order_by(rated_down.desc(), func.max(MessageRating.created_at).desc(), Message.id)
        .limit(limit)
    )
    return [
        RatedAnswer(
            message_id=message_id,
            conversation_id=conversation_id,
            rated_down=bool(down),
            conversation_owner=owner,
        )
        for message_id, conversation_id, down, owner in result.all()
    ]


def _surfaces(kind: RunKind) -> list[str]:
    return [surface.value for surface, of in KIND_OF_SURFACE.items() if of is kind]


def platform_work() -> ColumnElement[bool]:
    """Runs the platform made on its own to look after people, which nobody uses.

    Preparing nightly suggestions, keeping a person's memory tidy, proposing
    follow-up questions, deciding whether a channel wants an answer, a look through
    somebody's watch that found nothing. Its cost is real and stays in every bill; it
    is not a run, a person or a latency. Any other check of a watch and a message in a
    watched channel are an agent's own work on the same surface. Neither the platform's
    work nor a watch ever delegates, so a delegated run here is an agent's own.
    """
    return and_(
        AgentRun.surface.in_(_surfaces(RunKind.PLATFORM)),
        or_(
            AgentRun.surface != RunSurface.PROACTIVE.value,
            AgentRun.surface_name == ProactiveWork.PLATFORM_WORK.value,
            AgentRun.found_nothing.is_(True),
        ),
    )


def _platform_work_kind() -> ColumnElement[str]:
    """Which `PlatformWorkKind` a run was, of the runs `platform_work` holds."""
    roles = (
        PlatformWorkKind.DAILY_BRIEFING.value,
        PlatformWorkKind.MEMORY_MAINTENANCE.value,
        PlatformWorkKind.CHANNEL_DECISION.value,
    )
    return case(
        (
            AgentRun.surface == RunSurface.FOLLOW_UPS.value,
            PlatformWorkKind.FOLLOW_UPS.value,
        ),
        (AgentRun.found_nothing.is_(True), PlatformWorkKind.WATCH_CHECK.value),
        (AgentRun.system_role.in_(roles), AgentRun.system_role),
        else_=PlatformWorkKind.OTHER.value,
    )


_PARKED = (RunStatus.AWAITING_APPROVAL.value, RunStatus.AWAITING_ANSWER.value)


def background_work() -> ColumnElement[bool]:
    """Platform work that a view of what agents are doing leaves out.

    All of it except a run parked on a person's decision: whatever started that
    one, it goes no further until somebody finds it.
    """
    return and_(platform_work(), AgentRun.status.not_in(_PARKED))


def measurement() -> ColumnElement[bool]:
    """Runs that measure an agent or a workflow step, whose answers nobody asked for.

    Everything on the eval surface, and a step's runs under **Try**, which asks it each
    of its cases. Those stay on the workflow surface, whose approvals and questions wake
    the step, and are told by `is_test`. **Test step** leaves its run unmarked on
    purpose: one run is its person's own use. Marking every test-mode workflow run
    would take those out of what people use.
    """
    return or_(
        AgentRun.surface == RunSurface.EVAL.value,
        and_(AgentRun.surface == RunSurface.WORKFLOW.value, AgentRun.is_test.is_(True)),
    )


def own_use() -> ColumnElement[bool]:
    """Runs the person a run names asked for themselves.

    What counts as somebody using an agent, and when they last did. Their routines,
    watches, table columns and triggered workflows run in their name while they are
    away, and a visitor a widget's publisher stands in for is not the publisher. A
    delegated run was started by the agent that delegated it.
    """
    return and_(
        AgentRun.parent_run_id.is_(None),
        or_(
            AgentRun.surface.in_(_surfaces(RunKind.USE)),
            AgentRun.workflow_started_by_person.is_(True),
        ),
        AgentRun.initiated_by_publisher_fallback.is_(False),
        AgentRun.trigger_id.is_(None),
        AgentRun.routine_origin_id.is_(None),
        ~measurement(),
    )


def _counts_for_a_department() -> list[ColumnElement[bool]]:
    """The runs a department's cap holds: its members' own, not a routine's.

    A routine firing as its creator, a watch or briefing working in the
    background, and a visitor a widget's publisher stands in for name that person
    on the run but run under no department cap - the runner gives them none - so
    counting them would spend a cap that never held them. `routine_origin_id`
    outlives a deleted routine, whose runs lose `trigger_id`.
    """
    return [
        AgentRun.trigger_id.is_(None),
        AgentRun.routine_origin_id.is_(None),
        AgentRun.surface != RunSurface.PROACTIVE.value,
        AgentRun.initiated_by_publisher_fallback.is_(False),
    ]


async def proactive_spend_since(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    since: datetime,
    until: datetime | None = None,
) -> Decimal:
    """What the platform spent on one person's background work here since `since`, before optional `until` (#2301)."""
    query = select(func.coalesce(func.sum(AgentRun.cost_usd), 0)).where(
        AgentRun.organization_id == organization_id,
        AgentRun.user_id == user_id,
        AgentRun.surface == RunSurface.PROACTIVE.value,
        _in_proactivity_limit(),
        AgentRun.started_at >= since,
    )
    if until is not None:
        query = query.where(AgentRun.started_at < until)
    result = await db.execute(query)
    return Decimal(result.scalar_one())


def _in_proactivity_limit() -> ColumnElement[bool]:
    """Background runs that count toward a person's proactivity limit.

    A platform role such as memory maintenance has a budget of its own and is not
    something the person's limit should be spent on, so only unattributed runs and
    the daily briefing count here. An agent's own reply in a watched channel is for
    everyone there and names the member who turned that on only as a stand-in: the
    agent's and the organization's budgets hold it. The marker says so rather than
    `exposure_id`, which deleting the channel's binding clears.
    """
    return and_(
        or_(AgentRun.system_role.is_(None), AgentRun.system_role == DAILY_BRIEFING),
        AgentRun.initiated_by_publisher_fallback.is_(False),
    )


async def role_spend_since(
    db: AsyncSession,
    *,
    organization_id: UUID,
    role: str,
    since: datetime,
    until: datetime | None = None,
) -> Decimal:
    """What one system role spent in this organization since `since`, before optional `until`."""
    query = select(func.coalesce(func.sum(AgentRun.cost_usd), 0)).where(
        AgentRun.organization_id == organization_id,
        AgentRun.system_role == role,
        AgentRun.started_at >= since,
    )
    if until is not None:
        query = query.where(AgentRun.started_at < until)
    result = await db.execute(query)
    return Decimal(result.scalar_one())


async def spend_by_trigger_since(
    db: AsyncSession,
    *,
    trigger_ids: Sequence[UUID],
    since: datetime,
    until: datetime | None = None,
) -> dict[UUID, Decimal]:
    """What the runs each of these triggers started have cost since `since`.

    A trigger with no run in the window is absent rather than zero, so a caller asking
    about many reads one grouped row per spender and defaults the rest itself.
    `until`, when given, closes the window before it.
    """
    if not trigger_ids:
        return {}
    query = select(AgentRun.trigger_id, func.coalesce(func.sum(AgentRun.cost_usd), 0)).where(
        AgentRun.trigger_id.in_(list(trigger_ids)), AgentRun.started_at >= since
    )
    if until is not None:
        query = query.where(AgentRun.started_at < until)
    result = await db.execute(query.group_by(AgentRun.trigger_id))
    return {
        trigger_id: Decimal(total) for trigger_id, total in result.all() if trigger_id is not None
    }


async def recent_trigger_durations(
    db: AsyncSession, *, trigger_ids: Sequence[UUID], per_trigger: int
) -> dict[UUID, list[float]]:
    """How long, in seconds, the last `per_trigger` finished runs of each trigger took.

    One windowed query for every trigger, newest first; a trigger that has not
    finished a run is absent.
    """
    if not trigger_ids:
        return {}
    ranked = (
        select(
            AgentRun.trigger_id.label("trigger_id"),
            func.extract("epoch", AgentRun.ended_at - AgentRun.started_at).label("seconds"),
            func.row_number()
            .over(partition_by=AgentRun.trigger_id, order_by=AgentRun.started_at.desc())
            .label("rank"),
        )
        .where(
            AgentRun.trigger_id.in_(list(trigger_ids)),
            AgentRun.started_at.is_not(None),
            AgentRun.ended_at.is_not(None),
        )
        .subquery()
    )
    result = await db.execute(
        select(ranked.c.trigger_id, ranked.c.seconds).where(ranked.c.rank <= per_trigger)
    )
    durations: dict[UUID, list[float]] = {}
    for trigger_id, seconds in result.all():
        durations.setdefault(trigger_id, []).append(float(seconds))
    return durations


async def recent_role_runs(
    db: AsyncSession, *, organization_id: UUID, role: str, limit: int
) -> list[AgentRun]:
    """A system role's latest executions, newest first - its history in settings."""
    result = await db.execute(
        select(AgentRun)
        .where(AgentRun.organization_id == organization_id, AgentRun.system_role == role)
        .order_by(AgentRun.started_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def last_nightly_run_at(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> datetime | None:
    """The last nightly look attempt, excluding watches and unclassified legacy runs.

    Legacy NULL roles cannot distinguish a watch from a look. They still count
    toward spending, but cannot postpone a person's next nightly look.
    """
    result = await db.execute(
        select(func.max(AgentRun.started_at)).where(
            AgentRun.organization_id == organization_id,
            AgentRun.user_id == user_id,
            AgentRun.surface == RunSurface.PROACTIVE.value,
            AgentRun.system_role == DAILY_BRIEFING,
        )
    )
    return result.scalar_one_or_none()


async def sum_cost_since(
    db: AsyncSession,
    *,
    organization_id: UUID,
    since: datetime,
    until: datetime | None = None,
    agent_id: UUID | None = None,
    include_delegations: bool = False,
    exclude_run_id: UUID | None = None,
    group_id: UUID | None = None,
) -> Decimal:
    """Total run spend in a window - what a monthly budget is checked against.

    `group_id` narrows it to the runs that group's members started - a
    department's month, measured against the department's cap (#2072). Its
    members today, so somebody who joins brings their month with them.

    `agent_id` narrows the sum to one agent's runs, because the agent's cap has
    to be measured against the spend it is a cap *on*: checked against the
    organization's total it would be exhausted by the neighbours' runs while
    the agent's own spend stayed invisible in it.

    `include_delegations` decides whether the runs a delegation opened count, and
    the two callers want opposite answers because they are asking different
    questions.

    Left out by default, which is the organization's question - the bill. Every
    run shares one spend ledger, so a delegate's requests are already inside the
    parent run's `cost_usd`; a child row is the same money written down a second
    time, and summing both bills the organization twice for one request. That
    also makes the default the safe one for a caller added later: a total that
    does not double-count.

    Included when the question is one agent's month, because a delegate's rows
    are the only place its own spend is recorded. **Its own**, which for a delegate
    that delegates further means the requests that agent issued and its inline
    specialists' - but not its *published* delegates', because those have rows of
    their own. Every ledger entry carries two attributions: the delegation that made
    it, for the delegation panel, and the nearest agent-row it bills to, for this
    sum. A delegated row is the billed share, so a published delegate's inline
    specialist lands in the delegate's month (agenticos#228) while a published
    grandchild does not (agenticos#180) - the same money is never under one agent's
    month twice, and an inline specialist's spend is never left out of every month.
    A top-level row is still the whole run, descendants included - that is what the
    first question needs. That cap does not stop a run mid-delegation - inside a
    delegation the parent's caps bind, see `app/agents/factory.py` - but it is what
    makes "the researcher agent cost $40 this month" answerable and what a budget
    alert on that agent fires on.

    `exclude_run_id` leaves one run's row out, and the budget guard is the only
    caller that wants it: a baseline is what *other* runs have already spent, and
    the asking run's own spend is its ledger's. It matters on a resume, where the
    run keeps its row: a run that spent $6 and parked has `cost_usd = 6.00`
    committed, and the ledger is re-seeded with the same $6 so that finishing
    does not overwrite the cost with only what the continuation cost. Summed as
    well, the first model request of the continuation saw $12 against a $10 cap
    and refused a run with $4 of headroom (#15). A figure a person reads is not
    this - a report that hid the run somebody is looking at would be wrong - so
    it is off by default.
    """
    query = select(func.coalesce(func.sum(AgentRun.cost_usd), 0)).where(
        AgentRun.organization_id == organization_id,
        AgentRun.started_at >= since,
    )
    if until is not None:
        query = query.where(AgentRun.started_at < until)
    if agent_id is not None:
        query = query.where(AgentRun.agent_id == agent_id)
    if not include_delegations:
        query = query.where(AgentRun.parent_run_id.is_(None))
    if exclude_run_id is not None:
        query = query.where(AgentRun.id != exclude_run_id)
    if group_id is not None:
        query = query.where(_of_group(group_id), *_counts_for_a_department())
    result = await db.scalar(query)
    return Decimal(result or 0)


async def average_cost(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    model_label: str | None = None,
    sample: int,
) -> Decimal | None:
    """What one of this agent's recent finished runs cost on average, or None with none.

    Over its latest `sample` completed top-level runs, on one model when
    `model_label` is given - the basis of an eval's estimate, which is asked
    before anything runs and so can only lean on what already did. Not platform
    work, which says little about what an answer costs.
    """
    recent = (
        select(AgentRun.cost_usd)
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.agent_id == agent_id,
            AgentRun.parent_run_id.is_(None),
            AgentRun.status == RunStatus.COMPLETED.value,
            AgentRun.cost_usd.is_not(None),
            ~platform_work(),
            *([AgentRun.model_label == model_label] if model_label is not None else []),
        )
        .order_by(AgentRun.started_at.desc())
        .limit(sample)
        .subquery()
    )
    average = await db.scalar(select(func.avg(recent.c.cost_usd)))
    return Decimal(average) if average is not None else None


async def recent_usage(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID, sample: int
) -> tuple[int, float, float]:
    """How many of this agent's recent finished runs, and their average input and output tokens.

    Over its latest `sample` completed top-level runs that served somebody - not
    an eval's, a Builder test's or platform work - which is the traffic
    a change of model would reprice.
    """
    recent = (
        select(AgentRun.input_tokens, AgentRun.output_tokens)
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.agent_id == agent_id,
            AgentRun.parent_run_id.is_(None),
            AgentRun.status == RunStatus.COMPLETED.value,
            AgentRun.surface != RunSurface.EVAL.value,
            AgentRun.is_test.is_(False),
            ~platform_work(),
        )
        .order_by(AgentRun.started_at.desc())
        .limit(sample)
        .subquery()
    )
    count, input_tokens, output_tokens = (
        await db.execute(
            select(func.count(), func.avg(recent.c.input_tokens), func.avg(recent.c.output_tokens))
        )
    ).one()
    return int(count), float(input_tokens or 0), float(output_tokens or 0)


async def agents_of_runs(
    db: AsyncSession, run_ids: Sequence[UUID], *, organization_id: UUID
) -> dict[UUID, UUID]:
    """The agent each of these runs belongs to; a run retention has removed is absent."""
    if not run_ids:
        return {}
    result = await db.execute(
        select(AgentRun.id, AgentRun.agent_id).where(
            AgentRun.id.in_(list(run_ids)), AgentRun.organization_id == organization_id
        )
    )
    return {row.id: row.agent_id for row in result.all()}


async def eval_answers(
    db: AsyncSession, run_ids: Sequence[UUID], *, organization_id: UUID
) -> set[UUID]:
    """Those of these runs that answered an eval case."""
    if not run_ids:
        return set()
    result = await db.execute(
        select(AgentRun.id).where(
            AgentRun.id.in_(list(run_ids)),
            AgentRun.organization_id == organization_id,
            AgentRun.surface == RunSurface.EVAL.value,
        )
    )
    return set(result.scalars().all())


async def conversations_of_runs(
    db: AsyncSession, run_ids: Sequence[UUID], *, organization_id: UUID
) -> list[UUID]:
    """The conversations these runs answered in; a run without one names none."""
    if not run_ids:
        return []
    result = await db.scalars(
        select(AgentRun.conversation_id)
        .where(
            AgentRun.id.in_(list(run_ids)),
            AgentRun.organization_id == organization_id,
            AgentRun.conversation_id.is_not(None),
        )
        .distinct()
    )
    return [conversation_id for conversation_id in result.all() if conversation_id is not None]


async def cost_of_runs(
    db: AsyncSession, run_ids: Sequence[UUID], *, organization_id: UUID
) -> tuple[Decimal, bool]:
    """What these runs cost together, and whether any price was missing.

    A run retention has since deleted is a price missing too: the total is then
    what is left of it, and says so.
    """
    if not run_ids:
        return Decimal(0), False
    result = await db.execute(
        select(
            func.coalesce(func.sum(AgentRun.cost_usd), 0),
            func.coalesce(func.bool_or(AgentRun.cost_is_partial), False),
            func.count(AgentRun.id),
        ).where(AgentRun.id.in_(list(run_ids)), AgentRun.organization_id == organization_id)
    )
    total, partial, found = result.one()
    return Decimal(total), bool(partial) or found < len(set(run_ids))


async def spend_by_group(
    db: AsyncSession, *, organization_id: UUID, since: datetime
) -> list[tuple[UUID, Decimal, int]]:
    """Each group's spend since `since`: what its members' runs cost, and how many (#2072).

    Returns (group_id, total_cost, run_count) rows, only for groups that ran
    something. A person in two groups counts in both, because each group is
    measured against its own cap; these rows are not a partition of the bill.
    Platform work is in the cost, which the cap holds, and never in the count.
    Delegations are left out for the reason :func:`cost_breakdown` gives.
    """
    result = await db.execute(
        select(
            GroupMember.group_id,
            func.coalesce(func.sum(AgentRun.cost_usd), 0),
            func.count(AgentRun.id).filter(~platform_work()),
        )
        .join(GroupMember, GroupMember.user_id == AgentRun.user_id)
        .join(Group, Group.id == GroupMember.group_id)
        .where(
            Group.organization_id == organization_id,
            AgentRun.organization_id == organization_id,
            AgentRun.started_at >= since,
            AgentRun.parent_run_id.is_(None),
            *_counts_for_a_department(),
        )
        .group_by(GroupMember.group_id)
    )
    return [(group_id, Decimal(cost), int(runs)) for group_id, cost, runs in result.all()]


async def group_spend_rows(
    db: AsyncSession, *, organization_id: UUID, group_id: UUID, since: datetime, limit: int
) -> tuple[list[tuple[str, str, int, Decimal]], int]:
    """One group's spend since `since`, per member and agent - its export (#2072).

    Returns at most `limit` (email, agent name, run_count, total_cost) rows,
    costliest first, and how many there are in all - so an export over its cap
    is refused without the whole match being read. Counts and costs what
    :func:`spend_by_group` does, so a row can cost money and hold no run.
    """
    members = select(GroupMember.user_id).where(GroupMember.group_id == group_id)
    total = func.coalesce(func.sum(AgentRun.cost_usd), 0)
    runs = func.count(AgentRun.id).filter(~platform_work())
    result = await db.execute(
        select(User.email, Agent.name, runs, total, func.count().over())
        .join(User, User.id == AgentRun.user_id)
        .join(Agent, Agent.id == AgentRun.agent_id)
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.started_at >= since,
            AgentRun.parent_run_id.is_(None),
            AgentRun.user_id.in_(members),
            *_counts_for_a_department(),
        )
        .group_by(User.email, Agent.name)
        .order_by(total.desc(), User.email, Agent.name)
        .limit(limit)
    )
    found = result.all()
    rows = [(email, name, int(runs), Decimal(cost)) for email, name, runs, cost, _ in found]
    return rows, int(found[0][4]) if found else 0


async def group_top_agents(
    db: AsyncSession,
    *,
    organization_id: UUID,
    group_id: UUID,
    start: datetime,
    end: datetime,
    limit: int,
) -> list[tuple[UUID, str, int]]:
    """The agents a department's people used most in a window (#2101).

    Returns (agent_id, name, run_count) rows, busiest first. Only what people asked
    for themselves: the department's spend also holds work done in their name, such
    as a table column. Top-level runs only, like that spend: a delegation is the
    agent's own business.
    """
    runs = func.count(AgentRun.id)
    result = await db.execute(
        select(Agent.id, Agent.name, runs)
        .join(Agent, Agent.id == AgentRun.agent_id)
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.started_at >= start,
            AgentRun.started_at < end,
            AgentRun.parent_run_id.is_(None),
            _of_group(group_id),
            own_use(),
        )
        .group_by(Agent.id, Agent.name)
        .order_by(runs.desc(), Agent.name)
        .limit(limit)
    )
    return [(agent_id, name, int(count)) for agent_id, name, count in result.all()]


async def cost_breakdown(
    db: AsyncSession,
    *,
    organization_id: UUID,
    since: datetime,
    until: datetime | None = None,
    include_delegations: bool = False,
) -> list[tuple[UUID, str | None, Decimal, int]]:
    """Spend grouped by agent - the cost dashboard's main query.

    Returns (agent_id, model_label, total_cost, run_count) rows.

    `include_delegations` is the same switch, with the same default and for the
    same reason, as :func:`sum_cost_since`: a delegate's tokens are already inside
    the parent run's `cost_usd`, so counting the child row as well adds money
    nobody was charged. Left out, these rows sum to the organization's bill -
    which is what makes them safe to render beside it, and a breakdown totalling
    more than the total above it is the bug this default exists to stop.

    Passed `True` only where the question is genuinely one agent's - what did the
    researcher cost - because a delegate's rows are the only record of that.
    """
    query = (
        select(
            AgentRun.agent_id,
            AgentRun.model_label,
            func.coalesce(func.sum(AgentRun.cost_usd), 0),
            func.count(AgentRun.id),
        )
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.started_at >= since,
        )
        .group_by(AgentRun.agent_id, AgentRun.model_label)
        .order_by(func.coalesce(func.sum(AgentRun.cost_usd), 0).desc())
    )
    if until is not None:
        query = query.where(AgentRun.started_at < until)
    if not include_delegations:
        query = query.where(AgentRun.parent_run_id.is_(None))
    result = await db.execute(query)
    return [(row[0], row[1], Decimal(row[2]), row[3]) for row in result.all()]


@dataclass(frozen=True)
class AgentSpendRow:
    """One agent's line on the Spend tab.

    Three cost figures, deliberately, with three different names - which is the rule
    the whole page follows: a figure needing a different denominator needs a
    different word, never the same word with different arithmetic.

    Attributes:
        agent_id: The agent.
        agent_name: Its name. `CostByAgent` carried none, so the tab listed
            *model labels* where a reader expects an agent - which is also why
            this groups one row per agent rather than one per agent and model.
        cost_usd: What this agent's runs in the window cost, platform work
            included, **top-level runs only**, so the rows add up to the bill. A
            delegate's tokens are already inside its parent's row.
        run_count: Runs behind that figure.
        partial_run_count: How many of them could not be fully priced - some
            model in the run had no price, its delegates' included, because a
            tree shares one ledger. The figure is a floor by exactly that many
            runs, and saying "3 of 40 runs could not be priced" is the
            difference between a number a reader can act on and one they have
            to take on trust. It can exceed `run_count`: an unpriced tree that
            straddles the start of the window counts here on the agent its
            delegate ran as, whose top-level runs the delegation is not among,
            because the parent's row is outside the window and nothing else
            can carry the mark (#620).
        background_usd: The part of `cost_usd` that was platform work: what the
            platform did under this agent's name, and this agent's checks of a watch
            that found nothing. The tab shows it in a column of its own.
        background_run_count: The part of `run_count` behind `background_usd`.
        background_partial_run_count: The part of `partial_run_count` that was
            platform work, so each of the two costs says when it is only a floor.
        month_to_date_usd: This agent's **own** month, delegated rows and platform
            work included - because that is the spend its cap is a cap on, and a
            delegate's rows are the only record of what it itself did. It does not
            sum to the organization's month and is not drawn as if it did. Null
            where the caller asked for the window alone.
        monthly_cap_usd: The cap in the published spec, or null for an agent
            that sets none and beside a null month.
    """

    agent_id: UUID
    agent_name: str
    agent_slug: str
    """The handle, which is what the generated face beside this row is drawn
    from - so the spend table draws the same picture every other surface does."""
    agent_has_avatar: bool
    agent_avatar_color: int | None
    cost_usd: Decimal
    run_count: int
    partial_run_count: int
    background_usd: Decimal
    background_run_count: int
    background_partial_run_count: int
    month_to_date_usd: Decimal | None
    monthly_cap_usd: Decimal | None


async def spend_by_agent(
    db: AsyncSession,
    *,
    organization_id: UUID,
    since: datetime,
    until: datetime | None = None,
    month_since: datetime | None,
    user_id: UUID | None = None,
    group_id: UUID | None = None,
) -> list[AgentSpendRow]:
    """One row per agent for the Spend tab: the window, the month and the cap.

    Beside :func:`cost_breakdown` rather than replacing it. That one groups by
    agent *and model* and is what the usage email reports; this answers a
    different question - what a reader of one screen needs about one agent - and
    collapsing the two would make the email's model split disappear.

    Both windows in one query, by filtered aggregate, because two queries over
    the same rows is two round trips and a chance for them to disagree about
    which rows they saw.

    The cap is read as one JSONB path out of the published spec rather than by
    validating the spec. A cap has to render for an agent whose spec has stopped
    building - a deleted secret, a capability dropped in a deploy - and that is
    exactly the agent somebody is looking at the bill for.

    `user_id` narrows every aggregate to one person's runs, which is the whole of
    a `Scope.OWN` floor: a caller without organization-wide `runs:view` exports
    their own spend and no one else's, and the narrowing is a `WHERE` here rather
    than a filter applied after the sums - so both windows and the counts describe
    the same person's rows.

    `group_id` narrows them to the people of one group in the same way.

    `month_since` is None for a caller that shows the window alone. The rows then have no
    month and no cap, and an agent that did nothing in the window has no row.

    The unpriced count reaches one set of rows the top-level filter cannot: an
    unpriced delegation whose parent started before the window. The delegate's
    own spend is inside `spend_by_provider` and `spend_by_key` - their per-row
    sums are deliberately not windowed backwards (:func:`_own_cost`) - so those
    splits are a floor, and the tree's own mark sits on a parent row outside
    every aggregate here. Counted by distinct parent, the same trees-not-rows
    rule the top-level count follows, and gated on the parent being outside the
    window so a tree wholly inside it is never counted twice (#620).
    """
    window = [AgentRun.started_at >= since]
    if until is not None:
        window.append(AgentRun.started_at <= until)
    in_month = false() if month_since is None else AgentRun.started_at >= month_since
    top_level = and_(*window, AgentRun.parent_run_id.is_(None))
    platform = and_(top_level, platform_work())
    parent = aliased(AgentRun)
    straddling = and_(
        *window,
        AgentRun.cost_is_partial,
        select(parent.id)
        .where(parent.id == AgentRun.parent_run_id, parent.started_at < since)
        .exists(),
    )
    cap = AgentVersion.spec["budget"]["monthly_usd"]
    rows = await db.execute(
        select(
            Agent.id,
            Agent.name,
            Agent.slug,
            Agent.avatar_url.is_not(None),
            Agent.avatar_color,
            func.coalesce(func.sum(AgentRun.cost_usd).filter(top_level), 0),
            func.count(AgentRun.id).filter(top_level),
            func.count(AgentRun.id).filter(top_level, AgentRun.cost_is_partial)
            + func.count(AgentRun.parent_run_id.distinct()).filter(straddling),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(platform), 0),
            func.count(AgentRun.id).filter(platform),
            func.count(AgentRun.id).filter(platform, AgentRun.cost_is_partial),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(in_month), 0),
            cap.as_float(),
        )
        .join(AgentRun, AgentRun.agent_id == Agent.id)
        .outerjoin(AgentVersion, AgentVersion.id == Agent.current_version_id)
        .where(
            Agent.organization_id == organization_id,
            *([] if user_id is None else [AgentRun.user_id == user_id]),
            *([] if group_id is None else [_of_group(group_id)]),
            # The union of the two windows, so one pass serves both filters. A
            # row outside both contributes to neither aggregate and only costs
            # the scan it would have cost twice otherwise. `and_(*window)` before
            # the `or_`, not `or_(*window, ...)`: `window` is a *conjunction*
            # (`started_at >= since` and, when set, `<= until`), and spreading its
            # terms into the `or_` reads as `since_lo OR until_hi OR month`. The
            # `until_hi` disjunct then admits nearly every historical row, so an
            # agent whose only runs predate the window leaks in as a $0.00 line.
            or_(and_(*window), in_month),
        )
        .group_by(Agent.id, cap.as_float())
        .order_by(func.coalesce(func.sum(AgentRun.cost_usd).filter(top_level), 0).desc())
    )
    return [
        AgentSpendRow(
            agent_id=agent_id,
            agent_name=name,
            agent_slug=slug,
            agent_has_avatar=has_avatar,
            agent_avatar_color=avatar_color,
            cost_usd=Decimal(cost),
            run_count=runs,
            partial_run_count=unpriced,
            background_usd=Decimal(background),
            background_run_count=background_runs,
            background_partial_run_count=background_unpriced,
            month_to_date_usd=None if month_since is None else Decimal(month),
            monthly_cap_usd=(
                None if month_since is None or monthly_cap is None else Decimal(str(monthly_cap))
            ),
        )
        for (
            agent_id,
            name,
            slug,
            has_avatar,
            avatar_color,
            cost,
            runs,
            unpriced,
            background,
            background_runs,
            background_unpriced,
            month,
            monthly_cap,
        ) in rows.all()
    ]


def _spent_in(
    organization_id: UUID, since: datetime, until: datetime | None, group_id: UUID | None
) -> list[ColumnElement[bool]]:
    """The runs every split of the bill covers: a window's, everybody's or one group's."""
    return [
        AgentRun.organization_id == organization_id,
        AgentRun.started_at >= since,
        *([] if until is None else [AgentRun.started_at <= until]),
        *([] if group_id is None else [_of_group(group_id)]),
    ]


async def cache_collapses(
    db: AsyncSession,
    *,
    organization_id: UUID,
    since: datetime,
    until: datetime | None = None,
    group_id: UUID | None = None,
) -> list[tuple[UUID, str, str, str | None, int, int, int, int, bool, int | None]]:
    """Prompt-cache busts and expiries per agent and model over a window (#2109).

    Returns (agent_id, agent_name, agent_slug, model_label, busts, expiries,
    missed_tokens, run_count, agent_has_avatar, agent_avatar_color) rows, for
    pairs with at least one of either, most busts first. Every run counts, a
    delegate's too: each row is its own requests.
    """
    collapsed = or_(AgentRun.cache_busts > 0, AgentRun.cache_expiries > 0)
    busts = func.sum(AgentRun.cache_busts)
    result = await db.execute(
        select(
            Agent.id,
            Agent.name,
            Agent.slug,
            AgentRun.model_label,
            busts,
            func.sum(AgentRun.cache_expiries),
            func.sum(AgentRun.cache_missed_tokens),
            func.count(AgentRun.id),
            Agent.avatar_url.is_not(None),
            Agent.avatar_color,
        )
        .join(Agent, Agent.id == AgentRun.agent_id)
        .where(*_spent_in(organization_id, since, until, group_id), collapsed)
        .group_by(Agent.id, AgentRun.model_label)
        .order_by(busts.desc(), Agent.name)
    )
    return [
        (agent_id, name, slug, model, int(b), int(e), int(missed), int(runs), has_avatar, color)
        for agent_id, name, slug, model, b, e, missed, runs, has_avatar, color in result.all()
    ]


def _own_cost() -> ColumnElement[Decimal]:
    """What a run spent *itself*, with its delegations' share taken back out.

    Every run in a tree shares one spend ledger, so a parent's `cost_usd` already
    contains its children's. That left the two vendor questions with no right
    answer while each row could only be counted whole:

    * counting every row billed the money twice - $1.00 of work read as
      `openai 1.00` + `anthropic 0.40`, more than the organization was charged;
    * counting only top-level rows totalled correctly and then attributed the
      delegate's $0.40 to the *parent's* vendor, because that is the provider on
      the row being summed. Silently, with nothing on screen to hint at it.

    Subtracting the direct children's costs gives each row the spend it is
    actually responsible for, at the provider and the key it actually used. It
    nests: a child that delegated further has its own grandchildren subtracted the
    same way, once, by it. And summed over every row it still comes to the bill,
    because each non-top-level cost is added once by its own row and removed once
    by its parent's.

    The subquery is not windowed. A run can only start after its parent does, so a
    child inside the window whose parent started before it is the one asymmetric
    case: the child's own spend counts and the parent's does not, which is what a
    window over money spent *in* the window should say.
    """
    delegated = aliased(AgentRun)
    return AgentRun.cost_usd - (
        select(func.coalesce(func.sum(delegated.cost_usd), 0))
        .where(delegated.parent_run_id == AgentRun.id)
        .scalar_subquery()
    )


async def spend_by_provider(
    db: AsyncSession,
    *,
    organization_id: UUID,
    since: datetime,
    until: datetime | None = None,
    group_id: UUID | None = None,
) -> list[tuple[str | None, Decimal, int]]:
    """Spend grouped by model provider - "what did we spend at OpenAI".

    Reads the provider recorded *on the run*, not the one its model profile
    points at today: a repointed profile would otherwise rewrite what last
    month appears to have cost. Runs from before this was recorded group under
    NULL, which the caller renders as "not recorded" rather than as a provider.

    Every row counts, for its **own** spend - see :func:`_own_cost`. That is what
    lets a delegate on a second vendor appear here at all: the total still
    reconciles with the bill, and the attribution is no longer the parent's
    provider wearing the child's money.

    The count is runs that *touched* this vendor, which is why a pure orchestrator
    appears under its own provider with whatever it spent on deciding to delegate.
    """
    return await _own_spend_by_provider(
        db,
        organization_id=organization_id,
        since=since,
        conditions=_spent_in(organization_id, since, until, group_id),
    )


async def _own_spend_by_provider(
    db: AsyncSession,
    *,
    organization_id: UUID,
    since: datetime,
    conditions: Sequence[ColumnElement[bool]],
) -> list[tuple[str | None, Decimal, int]]:
    """The (provider, own spend, runs) rows of these runs, the biggest bill first.

    Own spend as :func:`_own_cost` defines it, with the delegations summed once and
    joined: a dashboard asks this of every run in its window, where a subquery per row
    costs more than all its other figures together. A delegation starts after its
    parent, so none of these runs has one from before `since`.
    """
    delegated = aliased(AgentRun)
    passed_on = (
        select(delegated.parent_run_id, func.sum(delegated.cost_usd).label("cost_usd"))
        .where(
            delegated.organization_id == organization_id,
            delegated.started_at >= since,
            delegated.parent_run_id.is_not(None),
        )
        .group_by(delegated.parent_run_id)
        .subquery()
    )
    spent = func.coalesce(func.sum(AgentRun.cost_usd - func.coalesce(passed_on.c.cost_usd, 0)), 0)
    result = await db.execute(
        select(AgentRun.provider, spent, func.count(AgentRun.id))
        .outerjoin(passed_on, passed_on.c.parent_run_id == AgentRun.id)
        .where(*conditions)
        .group_by(AgentRun.provider)
        .order_by(spent.desc(), AgentRun.provider)
    )
    return [(row[0], Decimal(row[1]), row[2]) for row in result.all()]


async def window_spend_by_provider(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
) -> list[tuple[str | None, Decimal]]:
    """What each provider was paid in a dashboard window: :func:`spend_by_provider`'s rows.

    Evals and platform work are in it, and a delegate counts under its own provider.
    Asked of one agent, it covers that agent's runs with everything they delegated and
    leaves out what the agent did for another one, as the window's cost does.
    """
    of_one_agent = where is not None and where.agent_id is not None
    conditions: list[ColumnElement[bool]] = _window_conditions(
        organization_id=organization_id,
        start=start,
        end=end,
        where=where,
        include_delegations=not of_one_agent,
        whole_bill=True,
    )
    if of_one_agent:
        delegated = aliased(AgentRun)
        tree = select(AgentRun.id).where(*conditions).cte("tree", recursive=True)
        tree = tree.union_all(select(delegated.id).join(tree, delegated.parent_run_id == tree.c.id))
        conditions = [AgentRun.id.in_(select(tree.c.id))]
    rows = await _own_spend_by_provider(
        db, organization_id=organization_id, since=start, conditions=conditions
    )
    return [(provider, cost) for provider, cost, _runs in rows]


async def spend_by_day(
    db: AsyncSession,
    *,
    organization_id: UUID,
    since: datetime,
    until: datetime | None = None,
    group_id: UUID | None = None,
) -> list[tuple[date, Decimal, int]]:
    """Spend per calendar day (UTC) over a window - the bill's shape over time.

    Each run's **own** spend, as :func:`spend_by_provider`, so the days sum to
    the same total as the other splits. A day with no runs has no row: the
    caller draws the gap.
    """
    day = func.date(func.timezone("UTC", AgentRun.started_at))
    result = await db.execute(
        select(day, func.coalesce(func.sum(_own_cost()), 0), func.count(AgentRun.id))
        .where(*_spent_in(organization_id, since, until, group_id))
        .group_by(day)
        .order_by(day)
    )
    return [(row[0], Decimal(row[1]), row[2]) for row in result.all()]


async def spend_by_key(
    db: AsyncSession,
    *,
    organization_id: UUID,
    since: datetime,
    until: datetime | None = None,
    group_id: UUID | None = None,
) -> list[tuple[UUID | None, str | None, Decimal, int]]:
    """Spend grouped by the stored key that paid for it.

    Left-joined, so a key deleted after it was used still shows its spend under
    a null label rather than dropping the rows: the money was spent whether or
    not the key still exists.

    Own spend per row, exactly as :func:`spend_by_provider` - a delegate running
    on a different stored key is the same defect in the same shape, and the same
    subtraction fixes it.
    """
    result = await db.execute(
        select(
            AgentRun.secret_id,
            OrganizationSecret.name,
            func.coalesce(func.sum(_own_cost()), 0),
            func.count(AgentRun.id),
        )
        .join(OrganizationSecret, OrganizationSecret.id == AgentRun.secret_id, isouter=True)
        .where(*_spent_in(organization_id, since, until, group_id))
        .group_by(AgentRun.secret_id, OrganizationSecret.name)
        .order_by(func.coalesce(func.sum(_own_cost()), 0).desc())
    )
    return [(row[0], row[1], Decimal(row[2]), row[3]) for row in result.all()]


async def spend_by_platform_work(
    db: AsyncSession,
    *,
    organization_id: UUID,
    since: datetime,
    until: datetime | None = None,
    group_id: UUID | None = None,
) -> list[tuple[PlatformWorkKind, Decimal, int, int]]:
    """What platform work was made of: (kind, cost, runs, runs with no full price) rows.

    The dearest first. Whole top-level runs, as :func:`spend_by_agent` counts them, so
    the rows add up to the platform work in its rows.
    """
    kind = _platform_work_kind()
    spent = func.coalesce(func.sum(AgentRun.cost_usd), 0)
    result = await db.execute(
        select(
            kind,
            spent,
            func.count(AgentRun.id),
            func.count(AgentRun.id).filter(AgentRun.cost_is_partial),
        )
        .where(
            *_spent_in(organization_id, since, until, group_id),
            AgentRun.parent_run_id.is_(None),
            platform_work(),
        )
        .group_by(kind)
        .order_by(spent.desc(), kind)
    )
    return [
        (PlatformWorkKind(name), Decimal(cost), runs, unpriced)
        for name, cost, runs, unpriced in result.all()
    ]


# All of these read the same half-open window [start, end) on `started_at` -
# the column the org+started index serves and the one the spend queries already
# filter on. `user_id` narrows to one person's runs, which is the whole of
# scope=own.


@dataclass(frozen=True, slots=True)
class RunFilter:
    """Which runs a dashboard aggregate counts, beyond the window itself.

    One object rather than a parameter per column, because the cards asking
    these questions are growing their own filters: a person may pin a card to
    one agent or to one colleague while the page's own filter stays where it
    is. Every aggregate below took `user_id` alone; adding the second beside it
    would have been eight signatures, and the third would be eight more.

    An empty filter is the organization's whole window, which is what the
    dashboard asks for by default. `group_id` narrows to the runs of the
    group's members today - a person who joins a department brings their past
    runs into its dashboard, which is the question "how does this team use
    agents" asks.
    """

    user_id: UUID | None = None
    agent_id: UUID | None = None
    group_id: UUID | None = None


_EVAL = measurement()
# The authoring assistant and the knowledge-gap drafter and classifier run on the eval
# surface like every system agent, but they improve agents and their knowledge rather
# than measure them, so the bill names them apart.
_IMPROVING_KINDS = (AgentKind.IMPROVER.value, AgentKind.DRAFTER.value, AgentKind.CLASSIFIER.value)
_AUTHORING = AgentRun.agent_id.in_(select(Agent.id).where(Agent.kind.in_(_IMPROVING_KINDS)))
_MEASURING = and_(_EVAL, ~_AUTHORING)


def _window_conditions(
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None,
    include_delegations: bool = False,
    whole_bill: bool = False,
) -> list[ColumnElement[bool]]:
    """The window every dashboard aggregate shares: the work agents did in it.

    Delegations are out by default, and so are two kinds of run nobody asked an
    agent for. Eval traffic - an eval run answering a dataset's cases, the judge
    grading them, and a workflow step tried on its cases - is `measurement`: counted in,
    one eval of a hundred cases outweighs a week of people. Platform work
    (`platform_work`) goes on for people who never open the product. `whole_bill` keeps
    both in, for an aggregate that separates them itself in the same scan to report their
    cost beside the rest.
    """
    filters = where or RunFilter()
    conditions: list[ColumnElement[bool]] = [
        AgentRun.organization_id == organization_id,
        AgentRun.started_at >= start,
        AgentRun.started_at < end,
    ]
    if filters.user_id is not None:
        conditions.append(AgentRun.user_id == filters.user_id)
    if filters.agent_id is not None:
        conditions.append(AgentRun.agent_id == filters.agent_id)
    if filters.group_id is not None:
        conditions.append(_of_group(filters.group_id))
    if not include_delegations:
        conditions.append(AgentRun.parent_run_id.is_(None))
    if not whole_bill:
        conditions += [~_EVAL, ~platform_work()]
    return conditions


def _counted(where: RunFilter | None) -> ColumnElement[bool]:
    """Which of the window's runs a count reads: one person's own use, or everybody's runs.

    An organization's or an agent's count holds the agent's unattended work too. Asked
    of a person, "how many runs" means the ones they made; what their routines and
    watches cost is still theirs, so a cost is never narrowed by this.
    """
    return true() if where is None or where.user_id is None else own_use()


async def count_runs(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
) -> int:
    """How many runs started in the window."""
    conditions = _window_conditions(
        organization_id=organization_id, start=start, end=end, where=where
    )
    result = await db.scalar(select(func.count(AgentRun.id)).where(*conditions, _counted(where)))
    return int(result or 0)


async def first_run_started_at(
    db: AsyncSession, *, organization_id: UUID, where: RunFilter | None = None
) -> datetime | None:
    """When the first run the dashboard counts started, whatever window it shows.

    The window's own aggregates cannot tell "never ran" from "nothing in this
    period"; this can, over the same filter and with evals and delegations out.
    """
    conditions = _window_conditions(
        organization_id=organization_id,
        start=datetime(1970, 1, 1, tzinfo=UTC),
        end=datetime.now(UTC),
        where=where,
    )
    return await db.scalar(select(func.min(AgentRun.started_at)).where(*conditions))


async def count_distinct_users(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
) -> int:
    """How many distinct people used an agent in the window (`own_use`).

    Nobody is counted for work done in their name while they were away, nor a
    publisher for their widget's visitors.

    Filterable like the rest, which is what makes "how many people used *this
    agent*" answerable; a `user_id` filter answers 1 or 0, and honestly.
    """
    conditions = _window_conditions(
        organization_id=organization_id, start=start, end=end, where=where
    )
    result = await db.scalar(
        select(func.count(func.distinct(AgentRun.user_id))).where(*conditions, own_use())
    )
    return int(result or 0)


async def latency_percentiles_ms(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
) -> tuple[float | None, float | None]:
    """p50 and p95 of started-to-finished, in milliseconds.

    Only finished runs enter the distribution: `ended_at` is nullable (a
    crashed or parked run has none), and a percentile over half-missing
    durations would be a number with no meaning. No finished runs -> (None,
    None), which the caller must keep distinct from a fast zero.
    """
    duration_ms = func.extract("epoch", AgentRun.ended_at - AgentRun.started_at) * 1000
    conditions = _window_conditions(
        organization_id=organization_id, start=start, end=end, where=where
    )
    result = await db.execute(
        select(
            func.percentile_cont(0.5).within_group(duration_ms),
            func.percentile_cont(0.95).within_group(duration_ms),
        ).where(*conditions, _counted(where), AgentRun.ended_at.is_not(None))
    )
    row = result.one()
    p50, p95 = row[0], row[1]
    return (
        float(p50) if p50 is not None else None,
        float(p95) if p95 is not None else None,
    )


@dataclass(frozen=True)
class WindowAggregates:
    """Every scalar the dashboard reads over one window, from one query."""

    total: int
    cost_usd: Decimal
    distinct_users: int
    p50_ms: float | None
    p95_ms: float | None
    eval_cost_usd: Decimal
    authoring_cost_usd: Decimal = Decimal(0)
    background_cost_usd: Decimal = Decimal(0)
    first_started_at: datetime | None = None
    """When the window's first run started - where its timeline begins."""
    automatic_runs: int = 0
    """The agent work nobody started themselves: a person's `usage_by_user` figure."""


async def window_aggregates(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
) -> WindowAggregates:
    """The window's scalars, and when its first run started, in a single SELECT.

    `count_runs`, `sum_cost_window`, `count_distinct_users` and
    `latency_percentiles_ms` all read this window's exact same rows and WHERE, so
    the dashboard asks for them once rather than four round trips. The count, sum
    and distinct see every row in the window; the percentiles need no
    `ended_at IS NOT NULL` of their own, because an unfinished run's duration is
    null and `percentile_cont` ignores a null the way the standalone function's
    explicit filter did - the same distribution, one query.

    Every figure is the agents' own work; `eval_cost_usd` is the eval traffic's
    cost from the same scan, so the bill can name it beside the rest,
    `authoring_cost_usd` the authoring assistant's, which runs on the same
    surface but improves agents rather than measuring them, and
    `background_cost_usd` the platform's own work. Counts and percentiles read the
    runs `_counted` names; the first run is any agent work's, so a person's timeline
    starts early enough to hold what their routines spent.
    """
    conditions = _window_conditions(
        organization_id=organization_id, start=start, end=end, where=where, whole_bill=True
    )
    duration_ms = func.extract("epoch", AgentRun.ended_at - AgentRun.started_at) * 1000
    work = and_(~_EVAL, ~platform_work())
    counted = and_(work, _counted(where))
    result = await db.execute(
        select(
            func.count(AgentRun.id).filter(counted),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(work), 0),
            func.count(func.distinct(AgentRun.user_id)).filter(own_use()),
            func.percentile_cont(0.5).within_group(duration_ms).filter(counted),
            func.percentile_cont(0.95).within_group(duration_ms).filter(counted),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(_MEASURING), 0),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(_EVAL, _AUTHORING), 0),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(platform_work()), 0),
            func.min(AgentRun.started_at).filter(work),
            func.count(AgentRun.id).filter(work, ~own_use()),
        ).where(*conditions)
    )
    (
        total,
        cost,
        distinct_users,
        p50,
        p95,
        eval_cost,
        authoring_cost,
        background_cost,
        first_started_at,
        automatic_runs,
    ) = result.one()
    return WindowAggregates(
        total=int(total or 0),
        cost_usd=Decimal(cost or 0),
        distinct_users=int(distinct_users or 0),
        p50_ms=float(p50) if p50 is not None else None,
        p95_ms=float(p95) if p95 is not None else None,
        eval_cost_usd=Decimal(eval_cost or 0),
        authoring_cost_usd=Decimal(authoring_cost or 0),
        background_cost_usd=Decimal(background_cost or 0),
        first_started_at=first_started_at,
        automatic_runs=int(automatic_runs or 0),
    )


async def window_totals(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
) -> tuple[int, Decimal, Decimal, Decimal, Decimal]:
    """The count and cost of a window's agent work, then the cost of its evals, of the
    authoring assistant and of the platform's background work, in one SELECT.

    The previous window is a delta against the current one - it reports only how
    many runs and how much they cost - so it does not pay for
    `window_aggregates`' distinct-user count or its two ordered-set percentiles,
    which make PostgreSQL sort the window's durations for numbers nobody reads.
    """
    conditions = _window_conditions(
        organization_id=organization_id, start=start, end=end, where=where, whole_bill=True
    )
    work = and_(~_EVAL, ~platform_work())
    result = await db.execute(
        select(
            func.count(AgentRun.id).filter(work, _counted(where)),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(work), 0),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(_MEASURING), 0),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(_EVAL, _AUTHORING), 0),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(platform_work()), 0),
        ).where(*conditions)
    )
    total, *costs = result.one()
    cost, eval_cost, authoring_cost, background_cost = (Decimal(each or 0) for each in costs)
    return int(total or 0), cost, eval_cost, authoring_cost, background_cost


@dataclass(frozen=True)
class WindowBreakdown:
    """The window's four keyed slices, read from one scan.

    A day's runs, completed and cost, and run counts by surface, status and model
    (with the provider that served it). One `GROUPING SETS` scan computes
    them together, and a `GROUPING` flag per set says which slice each row
    belongs to, so a genuine `NULL` surface is told apart from a row that is not
    a surface row at all.

    Each slice keeps the order its own query gave it: the days ascending, so the
    caller zero-fills straight through them; the dimension counts largest first.
    """

    by_day: list[tuple[date, int, int, Decimal, int]]
    by_surface: list[tuple[str, str, int]]
    """The surface, what its runs are called (`AgentRun.surface_name`), and how many."""
    by_status: list[tuple[str | None, int]]
    by_model: list[tuple[str | None, str | None, int, int]]
    partial_runs: int = 0
    """Completed runs that carry a partial reason; they stay in the `completed` count."""


async def window_breakdown(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
) -> WindowBreakdown:
    """The window's day, surface, status and model slices, in one query.

    Every grouping set carries every measure - runs, completed and cost - and the
    caller reads the ones its slice needs. Days are bucketed in UTC explicitly
    rather than in the session's timezone, so the same row lands on the same day
    whatever the connection is configured to.

    Asked of one person, the counts read their own use and the costs everything that
    ran in their name (`_counted`), so a day can cost money and hold no run. A
    surface, status or model with no counted run is left out.
    """
    day = func.date(func.timezone("UTC", AgentRun.started_at))
    conditions = _window_conditions(
        organization_id=organization_id, start=start, end=end, where=where
    )
    counted = _counted(where)
    runs = func.count(AgentRun.id).filter(counted)
    completed = func.count(AgentRun.id).filter(
        counted, AgentRun.status == RunStatus.COMPLETED.value
    )
    cost = func.coalesce(func.sum(AgentRun.cost_usd), 0)
    repaired = func.coalesce(func.sum(AgentRun.tool_args_repaired).filter(counted), 0)
    partial = func.count(AgentRun.id).filter(
        counted,
        AgentRun.status == RunStatus.COMPLETED.value,
        AgentRun.partial_reason.is_not(None),
    )
    result = await db.execute(
        select(
            func.grouping(day),
            func.grouping(AgentRun.surface),
            func.grouping(AgentRun.status),
            func.grouping(AgentRun.model_label),
            day,
            AgentRun.surface,
            AgentRun.status,
            AgentRun.model_label,
            AgentRun.provider,
            runs,
            completed,
            cost,
            repaired,
            partial,
            AgentRun.surface_name,
        )
        .where(*conditions)
        .group_by(
            func.grouping_sets(
                tuple_(day),
                tuple_(AgentRun.surface, AgentRun.surface_name),
                tuple_(AgentRun.status),
                tuple_(AgentRun.model_label, AgentRun.provider),
            )
        )
    )
    by_day: list[tuple[date, int, int, Decimal, int]] = []
    by_surface: list[tuple[str, str, int]] = []
    by_status: list[tuple[str | None, int]] = []
    by_model: list[tuple[str | None, str | None, int, int]] = []
    partial_runs = 0
    for row in result.all():
        g_day, g_surface, g_status, g_model = row[0], row[1], row[2], row[3]
        day_value, surface, status, model_label, provider = row[4], row[5], row[6], row[7], row[8]
        run_count, completed_count, cost_usd, repaired_count = row[9], row[10], row[11], row[12]
        if g_day == 0:
            by_day.append((day_value, run_count, completed_count, Decimal(cost_usd), int(row[13])))
        elif run_count == 0:
            continue
        elif g_surface == 0:
            by_surface.append((surface, row[14], run_count))
        elif g_status == 0:
            by_status.append((status, run_count))
            # Each run is in exactly one status row, so the rows sum to the window.
            partial_runs += int(row[13])
        elif g_model == 0:
            by_model.append((model_label, provider, run_count, int(repaired_count)))
    # Largest group first, ties broken by the label so the order is the same
    # every run: the old per-dimension ORDER BY had no tiebreaker and left tied
    # rows in whatever order the scan produced, which a byte-identical caller
    # cannot depend on.
    by_day.sort(key=lambda entry: entry[0])
    by_surface.sort(key=lambda entry: (-entry[2], entry[1]))
    by_status.sort(key=lambda entry: (-entry[1], entry[0] or ""))
    by_model.sort(key=lambda entry: (-entry[2], entry[0] or "", entry[1] or ""))
    return WindowBreakdown(
        by_day=by_day,
        by_surface=by_surface,
        by_status=by_status,
        by_model=by_model,
        partial_runs=partial_runs,
    )


async def runs_by_bin(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    step: timedelta,
    where: RunFilter | None = None,
) -> list[tuple[datetime, int, int, Decimal, int, int]]:
    """Runs, completions, cost, partial answers and failures per `step`-wide bin.

    Ascending and sparse. The partial answers are completions and stay in the
    completed count; a failure ran out of budget or was stopped in a loop as well
    as simply failed.

    Bins are aligned to `start` with `date_bin`, so a caller zero-filling from
    `start` in steps of `step` meets every bin this returns on the same instant.
    """
    bucket = func.date_bin(step, AgentRun.started_at, start)
    conditions = _window_conditions(
        organization_id=organization_id, start=start, end=end, where=where
    )
    counted = _counted(where)
    result = await db.execute(
        select(
            bucket,
            func.count(AgentRun.id).filter(counted),
            func.count(AgentRun.id).filter(counted, AgentRun.status == RunStatus.COMPLETED.value),
            func.coalesce(func.sum(AgentRun.cost_usd), 0),
            func.count(AgentRun.id).filter(
                counted,
                AgentRun.status == RunStatus.COMPLETED.value,
                AgentRun.partial_reason.is_not(None),
            ),
            func.count(AgentRun.id).filter(AgentRun.status.in_(_FAILED)),
        )
        .where(*conditions)
        .group_by(bucket)
        .order_by(bucket)
    )
    return [(row[0], row[1], row[2], Decimal(row[3]), row[4], row[5]) for row in result.all()]


async def runs_by_hour(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
) -> list[tuple[int, int, int]]:
    """Sparse (weekday, hour, runs) buckets - when the organization works.

    Weekday is Postgres' `dow`: 0 is Sunday. The caller maps it to whatever its
    locale calls the first day; storing the database's own answer keeps the
    arithmetic in one place and out of the service.

    In UTC for the same reason the daily buckets are, with the same
    consequence: an organization spread across timezones reads its own rhythm
    shifted, which is the honest answer until a run records where it came from.
    """
    stamp = func.timezone("UTC", AgentRun.started_at)
    weekday = func.extract("dow", stamp)
    hour = func.extract("hour", stamp)
    conditions = _window_conditions(
        organization_id=organization_id, start=start, end=end, where=where
    )
    result = await db.execute(
        select(weekday, hour, func.count(AgentRun.id))
        .where(*conditions, _counted(where))
        .group_by(weekday, hour)
        .order_by(weekday, hour)
    )
    return [(int(row[0]), int(row[1]), row[2]) for row in result.all()]


async def runs_by_agent(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
) -> list[tuple[UUID, str, int]]:
    """Run counts per agent, with the agent's name, most-used first.

    Inner join on purpose: `agent_id` cascades on delete, so a run without an
    agent does not exist and the join drops nothing.

    **The one composed block that counts delegations**, because it is the only
    one asking about an agent rather than about the organization. The card it
    feeds names as forgotten every published agent that is missing from these rows
    and on duty for nobody (`agents_on_duty`); excluded, an agent that runs four
    hundred times a day as somebody's delegate would be called that. A count that
    does not sum to `total_runs` is a documented asymmetry, and that is a false
    statement.

    So the bars here can exceed the total beside them, and
    :class:`app.schemas.stats.UsageStats` says which block does not sum. Asked of one
    person they do sum: nobody uses an agent by being helped by its delegate (`own_use`).
    """
    conditions = _window_conditions(
        organization_id=organization_id,
        start=start,
        end=end,
        where=where,
        include_delegations=True,
    )
    result = await db.execute(
        select(AgentRun.agent_id, Agent.name, func.count(AgentRun.id))
        .join(Agent, Agent.id == AgentRun.agent_id)
        .where(*conditions, _counted(where))
        .group_by(AgentRun.agent_id, Agent.name)
        .order_by(func.count(AgentRun.id).desc())
    )
    return [(row[0], row[1], row[2]) for row in result.all()]


async def sum_cost_window(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
) -> Decimal:
    """Model spend inside the window - the period half of the spend card.

    Distinct from `sum_cost_since`, which is open-ended and feeds budget
    enforcement: a budget is measured against the calendar month, a dashboard
    period against whatever window its filter chose.
    """
    conditions = _window_conditions(
        organization_id=organization_id, start=start, end=end, where=where
    )
    result = await db.scalar(
        select(func.coalesce(func.sum(AgentRun.cost_usd), 0)).where(*conditions)
    )
    return Decimal(result or 0)


def _tested_a_draft() -> ColumnElement[bool]:
    """Whether a run tested an unpublished draft, which it froze in `test_spec`.

    Every other run holds a JSON `null` there or nothing at all.
    """
    return func.jsonb_typeof(AgentRun.test_spec).is_not_distinct_from("object")


async def usage_by_version(
    db: AsyncSession,
    *,
    organization_id: UUID,
    agent_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
    include_delegations: bool = True,
) -> list[tuple[UUID | None, int | None, int, int, int, float | None, Decimal | None]]:
    """Per-version aggregates for one agent's runs in the window.

    Returns (agent_version_id, version, runs, completed_runs, partial_runs,
    p95_ms, avg_cost_usd) rows, oldest version first. `partial_runs` is the
    part of `completed_runs` whose answer is only part of the ask. LEFT JOIN
    because the runs' version id SET-NULLs when a version is deleted - the row survives as
    "version deleted", which is the whole reason the column is kept.

    Counts delegations, for the reason `list_runs` gives when narrowed to one
    agent: these are that agent's own runs, and a specialist that only ever
    executes as somebody's delegate would otherwise have nothing to compare
    across versions. `include_delegations=False` leaves them out, for a strip above a
    list that does. Asked of one person, it counts only the runs they started.
    Leaves eval runs out: an eval of a draft is attributed to no version and would
    read as "version deleted", and an eval of a version is a test of it, not the use
    of it this strip reports. A test of a draft in the Builder is left out for the
    first reason; a test of a published version stays, also once that version is
    deleted. An agent's own message in a watched channel runs on instructions written
    for that turn, attributed to no version either.
    `avg_cost_usd` is safe here because it averages one agent's rows rather than
    summing a parent together with its children - unless an agent delegates to
    itself, which nothing in the product does and which would show up as one
    version's average, not as a double bill.
    """
    duration_ms = func.extract("epoch", AgentRun.ended_at - AgentRun.started_at) * 1000
    conditions = _window_conditions(
        organization_id=organization_id,
        start=start,
        end=end,
        where=where,
        include_delegations=include_delegations,
    )
    result = await db.execute(
        select(
            AgentRun.agent_version_id,
            AgentVersion.version,
            func.count(AgentRun.id),
            func.count(AgentRun.id).filter(AgentRun.status == RunStatus.COMPLETED.value),
            func.count(AgentRun.id).filter(
                AgentRun.status == RunStatus.COMPLETED.value, AgentRun.partial_reason.is_not(None)
            ),
            func.percentile_cont(0.95)
            .within_group(duration_ms)
            .filter(AgentRun.ended_at.is_not(None)),
            func.avg(AgentRun.cost_usd),
        )
        .join(AgentVersion, AgentVersion.id == AgentRun.agent_version_id, isouter=True)
        .where(
            *conditions,
            _counted(where),
            AgentRun.surface_name != ProactiveWork.CHANNEL_REPLY.value,
            ~_tested_a_draft(),
            AgentRun.agent_id == agent_id,
        )
        .group_by(AgentRun.agent_version_id, AgentVersion.version)
        .order_by(AgentVersion.version.asc().nullsfirst())
    )
    return [
        (
            row[0],
            row[1],
            row[2],
            row[3],
            row[4],
            float(row[5]) if row[5] is not None else None,
            Decimal(row[6]) if row[6] is not None else None,
        )
        for row in result.all()
    ]


@dataclass(frozen=True, slots=True)
class PersonUsage:
    """One person's window: what they used, and what ran in their name."""

    user_id: UUID
    email: str
    full_name: str | None
    runs: int
    automatic_runs: int
    cost_usd: Decimal
    background_usd: Decimal
    last_run_at: datetime | None


@dataclass(frozen=True, slots=True)
class PeopleUsage:
    """The busiest people of a window, and everybody it cost money without using an agent.

    `idle_people` and `idle_cost_usd` cover the whole window, not the rows returned.
    """

    rows: list[PersonUsage]
    idle_people: int = 0
    idle_cost_usd: Decimal = Decimal(0)


async def usage_by_user(
    db: AsyncSession,
    *,
    organization_id: UUID,
    start: datetime,
    end: datetime,
    where: RunFilter | None = None,
    limit: int,
) -> PeopleUsage:
    """Per-person aggregates for the window, busiest first.

    The runs and the last one are the person's own use (`own_use`), and the automatic
    runs are the rest of the agent work in their name, routines and watches included.
    The cost is of both, with platform work for them apart. Somebody who used no agent
    but had one work in their name, or only cost money, has a row with no runs and no
    last one, after everybody who used an agent. Somebody for whom only the platform
    worked, on a free model, has none.

    The inner JOIN drops runs with no user behind them - a channel message from
    somebody with no account, or a run whose user was deleted - which is what
    keeps this table consistent with `count_distinct_users`, since SQL's
    COUNT(DISTINCT ...) ignores nulls the same way.

    Ordered by runs, then by email so equal counts do not reshuffle between
    two requests for the same window.
    """
    conditions = _window_conditions(
        organization_id=organization_id, start=start, end=end, where=where, whole_bill=True
    )
    people = (
        select(
            User.id,
            User.email,
            User.full_name,
            func.count(AgentRun.id).filter(own_use()).label("runs"),
            func.count(AgentRun.id).filter(~platform_work(), ~own_use()).label("automatic"),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(~platform_work()), 0).label("cost"),
            func.coalesce(func.sum(AgentRun.cost_usd).filter(platform_work()), 0).label(
                "background"
            ),
            func.max(AgentRun.started_at).filter(own_use()).label("last_run_at"),
        )
        .join(User, User.id == AgentRun.user_id)
        .where(*conditions, ~_EVAL)
        .group_by(User.id, User.email, User.full_name)
        .subquery()
    )
    total = people.c.cost + people.c.background
    idle = and_(people.c.runs == 0, total > 0)
    result = await db.execute(
        select(
            *people.c,
            func.count().filter(idle).over(),
            func.coalesce(func.sum(total).filter(idle).over(), 0),
        )
        .where(or_(people.c.runs > 0, people.c.automatic > 0, total > 0))
        .order_by(people.c.runs.desc(), people.c.email.asc())
        .limit(limit)
    )
    rows = result.all()
    if not rows:
        return PeopleUsage(rows=[])
    return PeopleUsage(
        rows=[PersonUsage(*row[:5], Decimal(row[5]), Decimal(row[6]), row[7]) for row in rows],
        idle_people=rows[0][8],
        idle_cost_usd=Decimal(rows[0][9]),
    )


async def count_unfinished_in_environment(
    db: AsyncSession, *, environment_id: UUID, organization_id: UUID
) -> int:
    """How many runs this environment resolved are still running or parked on a decision.

    Parked counts: a run waiting for approval resumes on the version it parked
    with, and its gated tools - a publish among them - run after the decision.
    """
    result = await db.scalar(
        select(func.count(AgentRun.id)).where(
            AgentRun.organization_id == organization_id,
            AgentRun.environment_id == environment_id,
            AgentRun.status.in_(
                [
                    RunStatus.RUNNING.value,
                    RunStatus.AWAITING_APPROVAL.value,
                    RunStatus.AWAITING_ANSWER.value,
                ]
            ),
        )
    )
    return int(result or 0)


async def count_pending_approval_runs(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
) -> int:
    """The caller's runs currently parked on a pending decision.

    Deliberately not window-bound: this is a queue depth, not a period stat -
    a run parked last month is still stuck today.

    Also deliberately without the delegation filter the window aggregates
    carry. A parked child is a stuck parent, and the card answers "why is my
    agent not finishing"; hiding the row that is actually waiting would answer
    "nothing is". Today it changes nothing, because a delegation is written to
    the database already finished and so never parks - but the day one can,
    this counts it instead of going quietly wrong.
    """
    result = await db.scalar(
        select(func.count(func.distinct(ToolApproval.run_id)))
        .join(AgentRun, AgentRun.id == ToolApproval.run_id)
        .where(
            ToolApproval.mcp_app_tool_call_id.is_(None),
            ToolApproval.organization_id == organization_id,
            ToolApproval.status == ApprovalStatus.PENDING.value,
            AgentRun.user_id == user_id,
        )
    )
    return int(result or 0)


async def count_unanswered_runs(db: AsyncSession, *, organization_id: UUID, user_id: UUID) -> int:
    """The person's runs parked on a question they have not answered (#3959)."""
    result = await db.scalar(
        select(func.count()).where(
            AgentRun.organization_id == organization_id,
            AgentRun.user_id == user_id,
            AgentRun.status == RunStatus.AWAITING_ANSWER.value,
        )
    )
    return int(result or 0)


@dataclass(frozen=True)
class Overnight:
    """How a person's unattended work ended in a stretch of time (#3959)."""

    finished: int
    failed: int
    budget_stopped: int
    held_back: int
    """Runs that refused a gated call nobody could approve and left it in their answer."""


_NIGHT_FAILED = (
    RunStatus.FAILED.value,
    RunStatus.GUARDRAIL_BLOCKED.value,
    RunStatus.LOOP_STOPPED.value,
)


async def overnight(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, since: datetime
) -> Overnight:
    """The person's routines, watches, triggers and schedules that ended since `since`.

    Top-level runs only, tests left out, and so is a watch's check that found nothing.
    `held_back` counts any of the person's runs, since only an unattended one can refuse
    a call for want of a person.
    """
    unattended = and_(
        or_(
            AgentRun.routine_origin_id.is_not(None),
            AgentRun.surface == RunSurface.SCHEDULE.value,
        ),
        ~platform_work(),
    )
    row = (
        await db.execute(
            select(
                func.count().filter(unattended, AgentRun.status == RunStatus.COMPLETED.value),
                func.count().filter(unattended, AgentRun.status.in_(_NIGHT_FAILED)),
                func.count().filter(unattended, AgentRun.status == RunStatus.BUDGET_EXCEEDED.value),
                func.count().filter(AgentRun.held_back_calls > 0),
            ).where(
                AgentRun.organization_id == organization_id,
                AgentRun.user_id == user_id,
                AgentRun.parent_run_id.is_(None),
                AgentRun.is_test.is_(False),
                AgentRun.ended_at >= since,
            )
        )
    ).one()
    return Overnight(*(int(value) for value in row))


async def create_approval(
    db: AsyncSession,
    *,
    approval_id: UUID,
    organization_id: UUID,
    run_id: UUID,
    agent_id: UUID,
    tool_id: str,
    tool_args: dict,
    capability_tool_id: str | None = None,
    context: dict[str, str] | None = None,
    account: str | None = None,
    subagent_name: str | None = None,
    subagent_agent_id: UUID | None = None,
    standing_consent_by: UUID | None = None,
    plan_approval_id: UUID | None = None,
    always_asks: bool = False,
    platform_call: bool = False,
    person_may_answer: bool = False,
    mcp_app_tool_call_id: UUID | None = None,
    mcp_app_requester_id: UUID | None = None,
    tool_call_id: str | None = None,
    reviewed_by: str | None = None,
    judged_by: str | None = None,
) -> ToolApproval:
    """Write one approval row: pending, already approved by standing consent or a reviewer,
    or refused by a judge.

    `standing_consent_by` is the account that waived this conversation's
    approvals, and the row it writes is `approved` with `decided_via` saying it
    was a standing consent rather than a click - so the queue never offers it and
    the record still says who authorised what (#925). With `plan_approval_id` the
    consent was that person's click on a plan listing this call (#3904).
    `reviewed_by` is the in-run approval reviewer that approved the call: the row
    is `approved`, decided via `reviewer`, with no person as decider.
    `judged_by` is the tool-call judge that refused the call before it was asked
    about: the row is `rejected`, decided via `judge`, with no person as decider.
    """
    standing = standing_consent_by is not None
    if plan_approval_id is not None and not standing:
        raise ValueError("A plan-approved call names the person who approved the plan")
    if reviewed_by is not None and standing:
        raise ValueError("A reviewer-approved call is not also a person's consent")
    if judged_by is not None and standing:
        raise ValueError("A call the judge refused is not also a person's consent")
    if judged_by is not None and reviewed_by is not None:
        raise ValueError("A call the judge refused is not also a reviewer's approval")
    judged = judged_by is not None
    decided = standing or reviewed_by is not None
    approval = ToolApproval(
        id=approval_id,
        organization_id=organization_id,
        run_id=run_id,
        agent_id=agent_id,
        tool_id=tool_id,
        tool_args=tool_args,
        capability_tool_id=capability_tool_id,
        context=context,
        account=account,
        subagent_name=subagent_name,
        subagent_agent_id=subagent_agent_id,
        always_asks=always_asks,
        platform_call=platform_call,
        person_may_answer=person_may_answer,
        mcp_app_tool_call_id=mcp_app_tool_call_id,
        mcp_app_requester_id=mcp_app_requester_id,
        status=(
            ApprovalStatus.APPROVED.value
            if decided
            else ApprovalStatus.REJECTED.value
            if judged
            else ApprovalStatus.PENDING.value
        ),
        decided_by_user_id=standing_consent_by,
        decided_by_reviewer=reviewed_by,
        decided_by_judge=judged_by,
        decided_at=datetime.now(UTC) if decided or judged else None,
        decided_via=(
            ApprovalDecidedVia.PLAN.value
            if plan_approval_id is not None
            else ApprovalDecidedVia.STANDING.value
            if standing
            else ApprovalDecidedVia.REVIEWER.value
            if reviewed_by is not None
            else ApprovalDecidedVia.JUDGE.value
            if judged
            else ApprovalDecidedVia.CLICK.value
        ),
        plan_approval_id=plan_approval_id,
        tool_call_id=tool_call_id,
    )
    db.add(approval)
    await db.flush()
    await db.refresh(approval)
    return approval


async def get_approval(
    db: AsyncSession, approval_id: UUID, *, organization_id: UUID, for_update: bool = False
) -> ToolApproval | None:
    """Read one approval; with `for_update`, hold its row for the transaction.

    Deciding twice is a check-then-act race: two approvers open the queue, one
    rejects and one approves within the same read-committed window, both read
    `pending`, both pass the guard, and the audit trail ends with two
    contradictory entries for one decision. `decide` takes the lock so the second
    caller waits and then finds the row no longer pending - the same shape as
    `claim_parked_run`.
    """
    query = select(ToolApproval).where(
        ToolApproval.id == approval_id,
        ToolApproval.organization_id == organization_id,
    )
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(query)
    return result.scalar_one_or_none()


@dataclass(frozen=True)
class ChatAsker:
    """The chat account behind a run that ran as the binding's publisher.

    Unverified: a platform display name is whatever its owner typed, so the
    reader is told which account asked and never given a name to trust.

    Attributes:
        platform: The chat platform the account is on.
        name: The display name, else `@handle`, else the platform's user id.
        bot_name: The bot the chat reached the agent through, or `None` once
            the binding is gone.
        handle: The account's handle as the platform gave it: a username, or for a
            WhatsApp customer the masked number (`•••• 1234`). Never a full number.
    """

    platform: str
    name: str
    bot_name: str | None
    handle: str | None = None


def asked_by_chat_account() -> ColumnElement[bool]:
    """Whether a chat account that nobody had linked asked, and no member did.

    Such a run acts as its binding's publisher, whom `user_id` then names, or as the
    agent itself, and then `user_id` is null.
    """
    return and_(
        AgentRun.channel_identity_id.is_not(None),
        or_(AgentRun.initiated_by_publisher_fallback, AgentRun.runs_as_agent),
    )


async def run_chat_askers(
    db: AsyncSession, *, organization_id: UUID, run_ids: Collection[UUID]
) -> dict[UUID, ChatAsker]:
    """The unverified chat account behind each run that one asked for (`asked_by_chat_account`)."""
    if not run_ids:
        return {}
    rows = await db.execute(
        select(AgentRun.id, ChannelIdentity, ChannelBot.name)
        .join(ChannelIdentity, ChannelIdentity.id == AgentRun.channel_identity_id)
        .outerjoin(AgentExposure, AgentExposure.id == AgentRun.exposure_id)
        .outerjoin(ChannelBot, ChannelBot.id == AgentExposure.channel_bot_id)
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.id.in_(run_ids),
            asked_by_chat_account(),
        )
    )
    return {
        run_id: ChatAsker(
            platform=identity.platform, name=chat_account_name(identity), bot_name=bot_name
        )
        for run_id, identity, bot_name in rows
    }


class RunStarter(NamedTuple):
    """Whose authority a run used, and whether that person asked for it.

    Attributes:
        user_id: The person it ran as, or `None` where it ran as nobody.
        for_a_visitor: It ran as its surface's publisher for somebody who is not
            signed in, so `user_id` did not ask.
        channel_identity_id: The chat account that asked, for a run from a channel.
    """

    user_id: UUID | None
    for_a_visitor: bool
    channel_identity_id: UUID | None = None


async def run_starters(
    db: AsyncSession, *, organization_id: UUID, run_ids: Collection[UUID]
) -> dict[UUID, RunStarter]:
    """Who started each of these runs, keyed by run; one query, and none for an empty set."""
    if not run_ids:
        return {}
    rows = await db.execute(
        select(
            AgentRun.id,
            AgentRun.user_id,
            AgentRun.initiated_by_publisher_fallback,
            AgentRun.channel_identity_id,
        ).where(AgentRun.organization_id == organization_id, AgentRun.id.in_(run_ids))
    )
    return {
        run_id: RunStarter(user_id, visitor, account) for run_id, user_id, visitor, account in rows
    }


def chat_account_name(identity: ChannelIdentity) -> str:
    """How a chat account is named to a reader: display name, handle, then id."""
    if identity.platform_display_name:
        return identity.platform_display_name
    if identity.platform_username:
        return f"@{identity.platform_username}"
    return identity.platform_user_id


@dataclass(frozen=True)
class ApprovalRow:
    """One row of the approvals queue, with the three names resolved.

    A projection rather than the ORM row, because every field a person actually
    reads on this queue lives in another table: the agent's name in `agents`, who
    triggered the run in `agent_runs`, and who decided in `users`. The alternative
    - relationships on `tool_approvals` plus eager loads - would put lazy-load
    machinery on a table written inside a run for the benefit of one list query.

    The field names match `ApprovalRead` so the schema validates straight from
    this; the duplication is the price of not making the model carry a view's
    shape.

    Attributes:
        agent_name: Whose run this is. `agent_id` names nothing to a reader, and a
            queue of tool ids with no agent is one people approve blind. Not
            optional: both `agent_id` and `run_id` are `ON DELETE CASCADE`, so an
            approval cannot outlive either, and an outer join here would be a
            branch the database makes unreachable.
        triggered_by_user_id: Who started the run. Null for a run nobody started
            as themselves - a widget's visitor is anonymous - and for a run whose
            user has since been deleted, since that column is `SET NULL`.
        triggered_by_email: That person, as something readable.
        asked_in_chat: The chat account that asked, for a run that ran as the
            binding's publisher or as the agent itself. Then both `triggered_by_*`
            fields are null: no member triggered it, and naming the publisher is
            what this replaces.
        decided_by_email: Who decided, for the record view. Null while the call is
            pending, and after a decider's account is deleted - the decision
            outlives the account, which is the point of an audit trail.
        decided_via: Whether somebody read these arguments and pressed a button,
            or the conversation had waived approvals in advance. Both are
            `approved`, and the record is only a record if it says which (#925).
        decided_by_reviewer: The approval reviewer that approved the call, when
            `decided_via` is `reviewer`.
        decided_by_judge: The tool-call judge that refused the call, when
            `decided_via` is `judge`.
    """

    id: UUID
    run_id: UUID
    agent_id: UUID
    agent_name: str
    tool_id: str
    tool_args: dict[str, Any]
    capability_tool_id: str | None
    context: dict[str, str] | None
    account: str | None
    subagent_name: str | None
    subagent_agent_id: UUID | None
    status: str
    triggered_by_user_id: UUID | None
    triggered_by_email: str | None
    decided_by_user_id: UUID | None
    decided_by_email: str | None
    decided_at: datetime | None
    decided_via: str
    note: str | None
    created_at: datetime | None
    decided_by_reviewer: str | None = None
    decided_by_judge: str | None = None
    parked_in_chat: bool = False
    """The run is on a chat platform with its chat recorded: the run half of
    `handback.continues_in_chat`, as SQL sees it."""
    continues_in_chat: bool = False
    """Set by the service, which knows who is asking."""
    asked_in_chat: ChatAsker | None = None
    content_hidden: bool = False
    """Set by the service when this reader may not see what the call quotes."""
    always_asks: bool = False
    """Only a person's answer to this call could let it run, so nobody may approve it unread."""
    platform_call: bool = False
    """One of the platform's own tools, as its binding marked it when the call parked."""
    person_may_answer: bool = False
    """The run's own person may answer it without `approvals:decide`."""
    may_approve: bool = False
    """Set by the service: whether an approval from this reader would be accepted."""
    approvable_by: str | None = None
    """Set by the service: who may approve it, as `approval_audience` names them."""
    in_voice_call: bool = False
    """Parked by a voice run, whose call ends its own requests instead of the hourly sweep."""
    expires_at: datetime | None = None
    """Set by the service: when a call nobody decided is refused by the sweep."""
    acts_for_user_id: UUID | None = None
    """Whose authority the run carries: who started it, or the binding's publisher for
    a run a chat account asked. Decides who may approve; never shown."""
    mcp_app_tool_call_id: UUID | None = None
    mcp_app_requester_id: UUID | None = None
    mcp_app_consumed_at: datetime | None = None


@dataclass(frozen=True)
class ApprovalFilters:
    """How the approvals queue is narrowed.

    Attributes:
        statuses: Which decisions to show. The default - pending only - is the
            queue; anything else is the record of what was decided, which is a
            different view of the same rows and deliberately has no buttons.
        triggered_by_user_id: Whose runs. Read off `agent_runs`, not off the
            approval, because an approval belongs to a run and a run belongs to a
            person. A chat stranger's run is left out: it ran under the
            publisher's user id, but the publisher did not trigger it.
        created_from: Inclusive lower bound on when the call was parked.
        created_to: Inclusive upper bound.
        outside_live_calls: Leave out the calls parked by a run a voice call is
            still on: the call decides those, and the console may not.
        answerable_by: Only the platform's own calls that always ask, on runs acting
            for this person.
        run_ids: Only the calls these runs parked on - a workflow run's agent steps.
    """

    statuses: Sequence[str] | None = None
    triggered_by_user_id: UUID | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    outside_live_calls: bool = False
    answerable_by: UUID | None = None
    run_ids: Sequence[UUID] | None = None


async def list_approvals(
    db: AsyncSession,
    *,
    organization_id: UUID,
    reader_id: UUID | None = None,
    filters: ApprovalFilters | None = None,
    oldest_first: bool = True,
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[ApprovalRow], int]:
    """The approvals queue, or the record of what was decided.

    Oldest first by default, because the queue drains from the top and age is a
    real dimension of it: nothing expires a parked call, so the oldest row can be
    from months ago and pretending otherwise would hide the queue's own problem.

    Both the page and the count are narrowed by the same filters. They are two
    queries, and a filter reaching one and not the other gives a total that
    describes different rows from the page under it.

    `created_at` alone is not an order, so `id` breaks the ties - and here they
    are the ordinary case rather than a coincidence. A run parks on *all* of its
    outstanding calls at once, in one loop inside one transaction, and
    `created_at` is `server_default=func.now()`, which Postgres answers with the
    *transaction* timestamp. So every call a fan-out parked carries a
    byte-identical value, their relative order is the planner's to choose, and a
    page boundary drawn through them lets one row come back on two pages or on
    neither.
    """
    narrowing = filters or ApprovalFilters()
    requester_id = case(
        (ToolApproval.mcp_app_tool_call_id.is_not(None), ToolApproval.mcp_app_requester_id),
        else_=AgentRun.user_id,
    )
    triggered_by = aliased(User)
    decided_by = aliased(User)
    chat_identity = aliased(ChannelIdentity)
    chat_exposure = aliased(AgentExposure)
    chat_bot = aliased(ChannelBot)
    asked_by_stranger = and_(ToolApproval.mcp_app_tool_call_id.is_(None), asked_by_chat_account())
    # Apply membership before counting and paging, including the CSV export.
    # A retained run with a deleted room must stay private.
    clauses: list[ColumnElement[bool]] = [
        ToolApproval.organization_id == organization_id,
        AgentRun.organization_id == organization_id,
        sources_visible(AgentRun.source_room_ids, organization_id, reader_id),
        or_(
            and_(AgentRun.conversation_id.is_(None), AgentRun.was_in_room.is_(False)),
            select(Conversation.id)
            .where(
                Conversation.id == AgentRun.conversation_id,
                Conversation.organization_id == organization_id,
                visible_to_run_reviewer(reader_id),
            )
            .exists(),
        ),
    ]
    clauses.append(
        ToolApproval.status.in_(list(narrowing.statuses))
        if narrowing.statuses
        else ToolApproval.status == ApprovalStatus.PENDING.value
    )
    if narrowing.triggered_by_user_id is not None:
        clauses.append(requester_id == narrowing.triggered_by_user_id)
        clauses.append(~asked_by_stranger)
    if narrowing.run_ids is not None:
        clauses.append(ToolApproval.run_id.in_(list(narrowing.run_ids)))
    if narrowing.created_from is not None:
        clauses.append(ToolApproval.created_at >= narrowing.created_from)
    if narrowing.created_to is not None:
        clauses.append(ToolApproval.created_at <= narrowing.created_to)
    if narrowing.outside_live_calls:
        clauses.append(
            or_(
                ToolApproval.mcp_app_tool_call_id.is_not(None),
                ~select(VoiceCall.id)
                .where(VoiceCall.run_id == ToolApproval.run_id, VoiceCall.ended_at.is_(None))
                .exists(),
            )
        )
    if narrowing.answerable_by is not None:
        clauses.append(AgentRun.user_id == narrowing.answerable_by)
        clauses.append(
            or_(
                ToolApproval.person_may_answer.is_(True),
                and_(ToolApproval.always_asks.is_(True), ToolApproval.platform_call.is_(True)),
            )
        )

    ordering = ToolApproval.created_at.asc() if oldest_first else ToolApproval.created_at.desc()
    rows = await db.execute(
        select(
            ToolApproval,
            Agent.name,
            requester_id,
            triggered_by.email,
            decided_by.email,
            AgentRun.surface.in_([surface.value for surface in CHANNEL_SURFACES])
            # A destination that lacks a required key reads as absent, as
            # `handback.chat_destination` reads it (it logs and returns None).
            & AgentRun.paused_state["channel_destination"].has_all(
                array(["bot_id", "platform_chat_id", "private_chat"])
            ),
            asked_by_stranger,
            chat_identity,
            chat_bot.name,
            AgentRun.modality,
        )
        # Inner for the agent and the run, outer for the two people. Both those
        # foreign keys are `ON DELETE CASCADE`, so an approval cannot outlive
        # either row and an outer join would be defending against a state the
        # database does not allow. The user columns are `SET NULL` and null while
        # a call is still pending, so a decision has to survive its decider's
        # account being deleted - that is what an audit trail is for.
        .join(Agent, Agent.id == ToolApproval.agent_id)
        .join(AgentRun, AgentRun.id == ToolApproval.run_id)
        .outerjoin(triggered_by, triggered_by.id == requester_id)
        .outerjoin(decided_by, decided_by.id == ToolApproval.decided_by_user_id)
        # Each of these reaches at most one row: an identity by its key, a
        # binding by its key, and a bot by the binding's, so none multiplies
        # the page or the count.
        .outerjoin(chat_identity, chat_identity.id == AgentRun.channel_identity_id)
        .outerjoin(chat_exposure, chat_exposure.id == AgentRun.exposure_id)
        .outerjoin(chat_bot, chat_bot.id == chat_exposure.channel_bot_id)
        .where(*clauses)
        .order_by(ordering, ToolApproval.id)
        .offset(skip)
        .limit(limit)
    )
    items = [
        ApprovalRow(
            id=approval.id,
            run_id=approval.run_id,
            agent_id=approval.agent_id,
            agent_name=agent_name,
            tool_id=approval.tool_id,
            tool_args=approval.tool_args,
            capability_tool_id=approval.capability_tool_id,
            context=approval.context,
            account=approval.account,
            subagent_name=approval.subagent_name,
            subagent_agent_id=approval.subagent_agent_id,
            status=approval.status,
            triggered_by_user_id=None if stranger else run_user_id,
            triggered_by_email=None if stranger else triggered_email,
            decided_by_user_id=approval.decided_by_user_id,
            decided_by_email=decided_email,
            decided_at=approval.decided_at,
            decided_via=approval.decided_via,
            decided_by_reviewer=approval.decided_by_reviewer,
            decided_by_judge=approval.decided_by_judge,
            note=approval.note,
            created_at=approval.created_at,
            always_asks=approval.always_asks,
            platform_call=approval.platform_call,
            person_may_answer=approval.person_may_answer,
            acts_for_user_id=run_user_id,
            mcp_app_tool_call_id=approval.mcp_app_tool_call_id,
            mcp_app_requester_id=approval.mcp_app_requester_id,
            mcp_app_consumed_at=approval.mcp_app_consumed_at,
            parked_in_chat=bool(parked_in_chat) and approval.mcp_app_tool_call_id is None,
            in_voice_call=modality == "voice" and approval.mcp_app_tool_call_id is None,
            asked_in_chat=(
                ChatAsker(
                    platform=identity.platform,
                    name=chat_account_name(identity),
                    bot_name=bot_name,
                    handle=identity.platform_username,
                )
                if stranger and identity is not None
                else None
            ),
        )
        for (
            approval,
            agent_name,
            run_user_id,
            triggered_email,
            decided_email,
            parked_in_chat,
            stranger,
            identity,
            bot_name,
            modality,
        ) in rows.all()
    ]
    count_query = (
        select(func.count(ToolApproval.id))
        .join(AgentRun, AgentRun.id == ToolApproval.run_id)
        .where(*clauses)
    )
    total = (await db.execute(count_query)).scalar() or 0
    return items, total


async def list_approvals_for_run(
    db: AsyncSession, *, run_id: UUID, organization_id: UUID
) -> list[ToolApproval]:
    """Every approval raised by one run, oldest first - what a resume checks."""
    result = await db.execute(
        select(ToolApproval)
        .where(
            ToolApproval.mcp_app_tool_call_id.is_(None),
            ToolApproval.run_id == run_id,
            ToolApproval.organization_id == organization_id,
        )
        .order_by(ToolApproval.created_at.asc())
    )
    return list(result.scalars().all())


async def list_unanswered_runs(
    db: AsyncSession, *, older_than: datetime, limit: int = 500
) -> list[AgentRun]:
    """Every run parked on a question since before `older_than` (#2064).

    Not scoped to an organization, for the reason :func:`list_stale_approvals`
    gives: its caller is the expiry sweep, which settles each run in its own
    organization. Do not copy this shape into anything a route can reach.
    """
    result = await db.execute(
        select(AgentRun)
        .where(
            AgentRun.status == RunStatus.AWAITING_ANSWER.value,
            AgentRun.ended_at < older_than,
            or_(
                AgentRun.paused_state["question_results"].is_(None),
                AgentRun.paused_state["question_results"] == {},
            ),
        )
        .order_by(AgentRun.ended_at.asc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def list_stale_approvals(
    db: AsyncSession, *, older_than: datetime, limit: int = 500
) -> list[ToolApproval]:
    """Every approval still pending that was raised before `older_than`.

    **Deliberately not scoped to an organization**, and the only query here that
    is not. Its caller is a schedule rather than a request: there is no tenant on
    a sweep, and one that took an organization would have to be handed every
    organization in the deployment by something that enumerated them - which is
    the same read with a loop around it and one more place to leave a tenant out.
    Nothing is returned to a caller who could see it; the rows go to the sweep,
    which settles each in its own organization. Do not copy this shape into
    anything a route can reach.

    `limit` bounds one pass rather than the work: a backlog is expired over
    several sweeps instead of one transaction holding every stale row in the
    deployment. Oldest first, so the ones that have waited longest go first and a
    backlog drains in the order it accumulated.

    A voice run's approvals are the call's: decided through its socket, expired
    by its own timeout, and by the voice reaper if the process died (#54).
    """
    result = await db.execute(
        select(ToolApproval)
        .join(AgentRun, AgentRun.id == ToolApproval.run_id)
        .where(
            ToolApproval.status == ApprovalStatus.PENDING.value,
            ToolApproval.created_at < older_than,
            or_(ToolApproval.mcp_app_tool_call_id.is_not(None), AgentRun.modality != "voice"),
        )
        .order_by(ToolApproval.created_at.asc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def list_stranded_runs(
    db: AsyncSession,
    *,
    decided_before: datetime,
    surfaces: Collection[str],
    continued_by: str | None = None,
    decided_by_key: bool = False,
    limit: int = 500,
) -> list[tuple[AgentRun, datetime]]:
    """Runs waiting on approval whose every call was decided before `decided_before`.

    With nothing pending, nobody can decide such a run again, so only a
    continuation can move it; one that never came leaves it parked for ever. Each
    run comes back with the time of its last decision. Voice runs are the call's
    and are left out, as in :func:`list_stale_approvals`.

    Not scoped to an organization, for the reason :func:`list_stale_approvals`
    gives: its caller is the sweep, which ends each run in its own organization.
    Do not copy this shape into anything a route can reach. Oldest run first.

    With `continued_by`, a job kind, only runs whose current park queued such a
    job (`paused_state.chat_continuation_approval_id`, one of the park's own
    approvals), and whose every job for that decision has finished. Filtered here
    rather than by the caller, so runs it would skip cannot fill the `limit`.

    With `decided_by_key`, only runs whose current park a key decided last with
    nothing queued (`paused_state.key_decided_approval_id`, one of the park's own
    approvals).
    """
    last_decided = func.max(ToolApproval.decided_at)
    query = select(AgentRun, last_decided)
    if continued_by is not None:
        queued_for = AgentRun.paused_state["chat_continuation_approval_id"].astext
        jobs = select(BackgroundJob.id).where(
            BackgroundJob.kind == continued_by,
            BackgroundJob.organization_id == AgentRun.organization_id,
            BackgroundJob.payload["approval_id"].astext == queued_for,
        )
        query = query.where(
            AgentRun.paused_state["tool_call_ids"].has_key(queued_for),
            jobs.exists(),
            ~jobs.where(BackgroundJob.status.in_(ACTIVE_STATUSES)).exists(),
        )
    if decided_by_key:
        query = query.where(
            AgentRun.paused_state["tool_call_ids"].has_key(
                AgentRun.paused_state["key_decided_approval_id"].astext
            )
        )
    result = await db.execute(
        query.join(ToolApproval, ToolApproval.run_id == AgentRun.id)
        .where(
            ToolApproval.mcp_app_tool_call_id.is_(None),
            AgentRun.status == RunStatus.AWAITING_APPROVAL.value,
            AgentRun.surface.in_(surfaces),
            AgentRun.modality != "voice",
        )
        .group_by(AgentRun.id)
        .having(
            func.count().filter(ToolApproval.status == ApprovalStatus.PENDING.value) == 0,
            last_decided < decided_before,
        )
        .order_by(AgentRun.ended_at.asc())
        .limit(limit)
    )
    # The HAVING clause drops a run with no decision, so the filter keeps every row.
    return [(run, decided_at) for run, decided_at in result.all() if decided_at is not None]


async def beat_run(
    db: AsyncSession,
    *,
    run_id: UUID,
    at: datetime,
    step: str | None = None,
    step_at: datetime | None = None,
) -> None:
    """Say a run is still being executed, and which tool it is in, while it is `running`.

    `step` is `None` while the model itself is working. `updated_at` is set to
    itself so the column's `onupdate` does not fire: it is the run's last
    *transition*, which a sign of life is not.
    """
    await db.execute(
        sql_update(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.status == RunStatus.RUNNING.value)
        .values(
            heartbeat_at=at,
            current_step=step,
            current_step_at=step_at,
            updated_at=AgentRun.updated_at,
        )
    )


async def fail_stale_runs(
    db: AsyncSession, *, older_than: datetime, ended_at: datetime, error: str
) -> list[AgentRun]:
    """End every run still `running` with no sign of life since `older_than`, and return them.

    A run's row is committed `running` before its model is called (#12), so a
    process that dies mid-run - SIGKILL, OOM, a deploy that does not drain -
    leaves a row nothing will ever finish. This is the write that bounds that:
    the sweep's, on a schedule, which is why it is unscoped like
    :func:`list_stale_approvals` and takes the same do-not-copy warning.

    One conditional UPDATE rather than a read-then-write per row. The guard on
    `status` re-evaluates against the committed row under the row lock, so a
    run that reached its own terminal write between the sweep's tick and this
    statement keeps its outcome - and a *live* run older than the ceiling that
    this does flip is flipped back by its own terminal write, which lands
    later and wins. `awaiting_approval` is deliberately not here: a parked row
    has a resolver, and the approvals sweep is its ceiling.

    A run's age is its **last sign of life**: the latest of its heartbeat, its
    last transition and its start. The heartbeat is what makes a short ceiling
    safe - a live run is stamped every few seconds however long its model
    takes (`app.services.run_heartbeat`). The transition still counts because
    a resume keeps the row's original start and flips it back to `running`
    with `mark_running`, whose UPDATE stamps `updated_at`: aged on its start or
    a heartbeat from before the park, a replay would be reaped the moment it
    began, and a scheduled trigger could fire on top of the approved call still
    executing. `GREATEST` skips nulls, so a never-touched orphan ages from its
    start, and one with none of the three from when its row was written.

    **A voice run is not this sweep's**: its call is heartbeated and hung up by
    the voice reaper, which closes the run with it (`close_voice_run`).
    """
    last_sign_of_life = func.coalesce(
        func.greatest(AgentRun.heartbeat_at, AgentRun.updated_at, AgentRun.started_at),
        AgentRun.created_at,
    )
    result = await db.execute(
        sql_update(AgentRun)
        .where(
            AgentRun.status == RunStatus.RUNNING.value,
            AgentRun.modality != "voice",
            last_sign_of_life < older_than,
        )
        .values(status=RunStatus.FAILED.value, ended_at=ended_at, error=error)
        .returning(AgentRun)
    )
    await db.flush()
    return list(result.scalars().all())


async def close_voice_run(
    db: AsyncSession,
    *,
    run_id: UUID,
    status: str,
    cost_usd: Decimal,
    ended_at: datetime,
    error: str | None,
) -> bool:
    """End a voice run no live process will finish, at the cost its call row recorded (#54).

    The sweep's, for a call whose process died, and a reconnect's, for the
    connection it took over (`close_orphaned`). Unscoped like `fail_stale_runs`:
    the sweep has no tenant. Only a run still `running` is touched, so a run its
    own `finish` closed is never rewritten.
    """
    result = await db.execute(
        sql_update(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.status == RunStatus.RUNNING.value)
        .values(status=status, cost_usd=cost_usd, ended_at=ended_at, error=error)
        .returning(AgentRun.id)
    )
    await db.flush()
    return result.first() is not None


async def record_live_cost(db: AsyncSession, *, run_id: UUID, cost_usd: Decimal) -> None:
    """Write a live call's spend so far onto its run, for every other run's budget baseline (#54).

    Baselines sum `agent_runs.cost_usd`, and a text run writes it only at its
    end - seconds later. A call lasts up to fifty minutes, so its heartbeat
    writes it as it goes. Only while the run is `running`: the run's `finish`
    writes the final figure, and a heartbeat landing after it must not undo that.
    """
    await db.execute(
        sql_update(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.status == RunStatus.RUNNING.value)
        .values(cost_usd=cost_usd)
    )
    await db.flush()


async def expire_pending_approvals(db: AsyncSession, *, run_id: UUID, decided_at: datetime) -> int:
    """Expire, with no decider, every approval an ended call left pending (#54).

    The call's teardown, the sweep and a reconnect's takeover each call it once
    nothing is left to decide them. Unscoped for the same reason as
    :func:`close_voice_run`; `run_id` names one run.
    """
    result = await db.execute(
        sql_update(ToolApproval)
        .where(
            ToolApproval.run_id == run_id,
            ToolApproval.status == ApprovalStatus.PENDING.value,
            ToolApproval.mcp_app_tool_call_id.is_(None),
        )
        .values(status=ApprovalStatus.EXPIRED.value, decided_by_user_id=None, decided_at=decided_at)
        .returning(ToolApproval.id)
    )
    await db.flush()
    return len(result.all())


async def decide_approval(
    db: AsyncSession,
    *,
    approval: ToolApproval,
    status: str,
    decided_by_user_id: UUID | None,
    decided_at: datetime,
    note: str | None = None,
) -> ToolApproval:
    approval.status = status
    approval.decided_by_user_id = decided_by_user_id
    approval.decided_at = decided_at
    approval.note = note
    db.add(approval)
    await db.flush()
    await db.refresh(approval)
    return approval


def served_runs(*, organization_id: UUID, since: datetime) -> list[ColumnElement[bool]]:
    """The runs that served somebody since `since` - what improving an agent reads
    as evidence, and what says an agent needs attention.

    Never an eval run: the assistant is checked by evals, so the runs those
    produce - the cases, their reruns, the judge and the assistant's own - stay
    out of what it reads. Never a Builder test run, which is the author trying
    things rather than a reader being served, never a delegate's run, whose
    prompt is its parent's wording rather than a person's, and never platform
    work, which nobody uses.
    """
    return [
        AgentRun.organization_id == organization_id,
        AgentRun.surface != RunSurface.EVAL.value,
        AgentRun.is_test.is_(False),
        AgentRun.parent_run_id.is_(None),
        ~platform_work(),
        AgentRun.started_at >= since,
    ]


def on_current_version() -> ColumnElement[bool]:
    """A run of the version its agent's default environment serves now.

    Publishing moves `current_version_id`, so what an earlier version did stops
    counting against the agent the moment another version serves people.
    """
    return AgentRun.agent_version_id == (
        select(Agent.current_version_id).where(Agent.id == AgentRun.agent_id).scalar_subquery()
    )


_FAILED = (RunStatus.FAILED.value, RunStatus.BUDGET_EXCEEDED.value, RunStatus.LOOP_STOPPED.value)


async def failed_by_agent(
    db: AsyncSession, *, organization_id: UUID, start: datetime, end: datetime
) -> dict[UUID, int]:
    """How many of each agent's served runs started in the window failed, by agent -
    only runs of the version it serves now."""
    result = await db.execute(
        select(AgentRun.agent_id, func.count())
        .where(
            *served_runs(organization_id=organization_id, since=start),
            on_current_version(),
            AgentRun.started_at < end,
            AgentRun.status.in_(_FAILED),
        )
        .group_by(AgentRun.agent_id)
    )
    return {agent_id: int(count) for agent_id, count in result.all()}


async def associate_auxiliary_conversation(
    db: AsyncSession, run: AgentRun, conversation_id: UUID
) -> None:
    """Keep an auxiliary run under its source conversation's read permissions.

    The runner deliberately assembled it without conversation resources: linking
    the row afterwards grants no tools and changes no conversation state.
    """
    run.conversation_id = conversation_id
    run.source_room_ids = list(await rooms_quoted_in(db, conversation_id)) or None
    await db.flush()


async def record_attachment_lookup(db: AsyncSession, run: AgentRun) -> None:
    """Record a real earlier-attachment lookup, so workspace-less turns close nothing."""
    run.earlier_attachments_checked = True
    db.add(run)
    await db.flush()


async def latest_terminal_for_trigger(
    db: AsyncSession,
    *,
    organization_id: UUID,
    trigger_id: UUID,
) -> UUID | None:
    """Use the latest admitted root run, independent of callback or rescue order."""
    return await db.scalar(
        select(AgentRun.id)
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.parent_run_id.is_(None),
            or_(
                AgentRun.trigger_id == trigger_id,
                and_(AgentRun.routine_kind == "trigger", AgentRun.routine_origin_id == trigger_id),
            ),
            AgentRun.status.in_(
                [
                    RunStatus.COMPLETED.value,
                    RunStatus.FAILED.value,
                    RunStatus.LOOP_STOPPED.value,
                    RunStatus.BUDGET_EXCEEDED.value,
                    RunStatus.GUARDRAIL_BLOCKED.value,
                ]
            ),
        )
        .order_by(
            func.coalesce(AgentRun.routine_activation_at, AgentRun.started_at, AgentRun.ended_at)
            .desc()
            .nulls_last(),
            AgentRun.ended_at.desc().nulls_last(),
            AgentRun.id.desc(),
        )
        .limit(1)
    )


async def reserve_own_account_approvals(db: AsyncSession, *, organization_id: UUID) -> None:
    """Leave every waiting call through a person's own account to `approvals:decide`."""
    await db.execute(
        sql_update(ToolApproval)
        .where(
            ToolApproval.organization_id == organization_id,
            ToolApproval.status == ApprovalStatus.PENDING.value,
            ToolApproval.person_may_answer.is_(True),
        )
        .values(person_may_answer=False)
    )
    await db.flush()


async def approved_plans(
    db: AsyncSession, *, run: AgentRun, user_id: UUID, tool_id: str
) -> list[ToolApproval]:
    """This run's plans its own person clicked to approve, newest first (#3904).

    Only the run's own platform call, approved by a click of `user_id`: never a
    delegate's, a page action's, or one decided by standing consent.
    """
    rows = await db.scalars(
        select(ToolApproval)
        .where(
            ToolApproval.run_id == run.id,
            ToolApproval.organization_id == run.organization_id,
            ToolApproval.tool_id == tool_id,
            ToolApproval.platform_call.is_(True),
            ToolApproval.mcp_app_tool_call_id.is_(None),
            ToolApproval.subagent_name.is_(None),
            ToolApproval.status == ApprovalStatus.APPROVED.value,
            ToolApproval.decided_via == ApprovalDecidedVia.CLICK.value,
            ToolApproval.decided_by_user_id == user_id,
        )
        .order_by(ToolApproval.decided_at.desc())
    )
    return list(rows)


async def plan_uses(db: AsyncSession, *, plan_approval_id: UUID) -> int:
    """How many calls already ran under this plan, whichever of its steps."""
    count = await db.scalar(
        select(func.count())
        .select_from(ToolApproval)
        .where(ToolApproval.plan_approval_id == plan_approval_id)
    )
    return int(count or 0)


async def remembered_tool_approval(
    db: AsyncSession,
    *,
    run: AgentRun,
    user_id: UUID,
    tool_name: str,
    account: str | None,
) -> ToolApproval | None:
    """A click for this person, version, tool and account, within its chosen scope."""
    from app.db.models.organization import OrganizationMember

    return await db.scalar(
        select(ToolApproval)
        .join(AgentRun, ToolApproval.run_id == AgentRun.id)
        .join(
            OrganizationMember,
            and_(
                OrganizationMember.organization_id == ToolApproval.organization_id,
                OrganizationMember.user_id == user_id,
            ),
        )
        .where(
            ToolApproval.mcp_app_tool_call_id.is_(None),
            ToolApproval.organization_id == run.organization_id,
            ToolApproval.agent_id == run.agent_id,
            ToolApproval.tool_id == tool_name,
            ToolApproval.account.is_not_distinct_from(account),
            ToolApproval.subagent_name.is_(None),
            ToolApproval.always_asks.is_(False),
            ToolApproval.status == ApprovalStatus.APPROVED.value,
            ToolApproval.decided_via == ApprovalDecidedVia.CLICK.value,
            ToolApproval.decided_by_user_id == user_id,
            ToolApproval.decided_at >= OrganizationMember.joined_at,
            AgentRun.agent_version_id == run.agent_version_id,
            ~_tested_a_draft(),
            AgentRun.surface == RunSurface.WEB.value,
            or_(
                ToolApproval.remember_scope == "agent",
                and_(
                    ToolApproval.remember_scope == "conversation",
                    AgentRun.conversation_id == run.conversation_id,
                    AgentRun.conversation_id.is_not(None),
                ),
            ),
        )
        .order_by(ToolApproval.decided_at.desc())
        .limit(1)
    )


async def forget_tool_consent(db: AsyncSession, approval: ToolApproval) -> None:
    """Withdraw a remembered choice from every click of this person that made it."""
    same = [
        ToolApproval.organization_id == approval.organization_id,
        ToolApproval.agent_id == approval.agent_id,
        ToolApproval.tool_id == approval.tool_id,
        ToolApproval.account.is_not_distinct_from(approval.account),
        ToolApproval.decided_by_user_id == approval.decided_by_user_id,
        ToolApproval.remember_scope == approval.remember_scope,
    ]
    if approval.remember_scope == "conversation":
        chat = select(AgentRun.conversation_id).where(AgentRun.id == approval.run_id)
        same.append(
            ToolApproval.run_id.in_(
                select(AgentRun.id).where(AgentRun.conversation_id == chat.scalar_subquery())
            )
        )
    await db.execute(
        sql_update(ToolApproval)
        .where(or_(ToolApproval.id == approval.id, and_(*same)))
        .values(remember_scope=None)
        .execution_options(synchronize_session=False)
    )
    await db.refresh(approval)


async def list_tool_consents(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> list[tuple[ToolApproval, str]]:
    rows = await db.execute(
        select(ToolApproval, Agent.name)
        .join(Agent, Agent.id == ToolApproval.agent_id)
        .where(
            ToolApproval.mcp_app_tool_call_id.is_(None),
            ToolApproval.organization_id == organization_id,
            ToolApproval.decided_by_user_id == user_id,
            ToolApproval.remember_scope.is_not(None),
        )
        .order_by(ToolApproval.decided_at.desc())
    )
    return [(row[0], row[1]) for row in rows]


async def latest_for_channel_sender(
    db: AsyncSession,
    *,
    organization_id: UUID,
    conversation_id: UUID | None,
    identity_id: UUID,
    prefer_running: bool = False,
) -> AgentRun | None:
    if conversation_id is None:
        return None
    result = await db.execute(
        select(AgentRun)
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.conversation_id == conversation_id,
            AgentRun.channel_identity_id == identity_id,
            AgentRun.parent_run_id.is_(None),
        )
        .order_by(
            (AgentRun.status == RunStatus.RUNNING.value).desc()
            if prefer_running
            else AgentRun.created_at.desc(),
            AgentRun.created_at.desc(),
            AgentRun.id,
        )
        .limit(1)
    )
    return result.scalar_one_or_none()


async def request_channel_stop(db: AsyncSession, *, run: AgentRun) -> None:
    run.channel_stop_requested_at = datetime.now(UTC)
    await db.flush()
    await db.refresh(run)


async def run_id_for_routine_activation(
    db: AsyncSession, *, organization_id: UUID, trigger_id: UUID, activation_id: UUID
) -> UUID | None:
    """One fire's root run, without a history page or count."""
    # A literal JSON key lets prepared plans match the expression index.
    activation = literal_column("agent_runs.routine_policy ->> 'activation_id'", type_=Text())
    return await db.scalar(
        select(AgentRun.id)
        .where(
            AgentRun.organization_id == organization_id,
            AgentRun.routine_origin_id == trigger_id,
            AgentRun.routine_kind == "trigger",
            AgentRun.parent_run_id.is_(None),
            activation == str(activation_id),
        )
        .limit(1)
    )


async def record_workspace_origins(
    db: AsyncSession, *, run: AgentRun, origins: Sequence[dict[str, str]]
) -> None:
    """Merge actual opened workspace references across approval continuations."""
    kept = {entry["workspace_id"]: entry for entry in run.workspace_origins or []}
    kept.update({entry["workspace_id"]: entry for entry in origins})
    run.workspace_origins = list(kept.values())
    await db.flush()


async def consume_mcp_app_approval(
    db: AsyncSession, *, approval: ToolApproval, at: datetime
) -> None:
    """Consume an already row-locked page approval before dispatch, never after the network call."""
    approval.mcp_app_consumed_at = at
    await db.flush()
    await db.refresh(approval)


async def version_numbers_of(
    db: AsyncSession, *, organization_id: UUID, run_ids: Collection[UUID]
) -> dict[UUID, int]:
    """The version number each of these agent runs executed, in one query.

    A run of another organization, a run that recorded no version and a version
    since deleted are left out.
    """
    if not run_ids:
        return {}
    rows = await db.execute(
        select(AgentRun.id, AgentVersion.version)
        .join(AgentVersion, AgentVersion.id == AgentRun.agent_version_id)
        .where(
            AgentRun.organization_id == organization_id,
            AgentVersion.organization_id == organization_id,
            AgentRun.id.in_(run_ids),
        )
    )
    return dict(rows.tuples().all())
