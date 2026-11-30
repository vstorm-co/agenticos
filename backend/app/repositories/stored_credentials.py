"""The rows that keep text a person wrote, read a batch at a time so their credentials can be cleared.

Every reader walks its table by primary key, past the last id the previous batch
returned, so a sweep that stops can carry on from where it stopped. A write
leaves `updated_at` as it was: clearing a credential is not an edit, and a
conversation's `updated_at` orders the sidebar.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from pydantic_ai_harness.ask_user import TOOL_NAME as ASK_USER_TOOL
from sqlalchemy import Select, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, load_only

from app.db.models.agent_run import AgentRun, ToolApproval
from app.db.models.background_job import BackgroundJob
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.run_manifest import RunManifest
from app.db.models.workflow_approval import WorkflowApproval
from app.db.models.workflow_run import NodeAttempt

FINISHED_JOB_STATUSES = ("succeeded", "dead", "cancelled")

type Clearable = (
    Message
    | ToolCall
    | Conversation
    | RunManifest
    | AgentRun
    | ToolApproval
    | WorkflowApproval
    | NodeAttempt
    | BackgroundJob
)


@dataclass(frozen=True)
class Window:
    """Which rows one batch reads.

    Attributes:
        after: The last id the previous batch returned; None from the start.
        limit: How many rows at most.
        organization_id: Only this organization's rows, when given.
        since: Only rows written at or after this moment, when given.
        until: Only rows written before this moment, when given.
        lock: Whether the rows are locked for the rest of the transaction - a sweep
            that writes locks them, a dry run does not.
    """

    after: UUID | None
    limit: int
    organization_id: UUID | None = None
    since: datetime | None = None
    until: datetime | None = None
    lock: bool = True


async def _batch[T: Clearable](
    db: AsyncSession,
    statement: Select[T, UUID] | Select[T, UUID | None],
    *,
    window: Window,
    key: InstrumentedAttribute[UUID],
    owner: InstrumentedAttribute[UUID] | InstrumentedAttribute[UUID | None],
    written: InstrumentedAttribute[datetime],
    model: type[T],
) -> list[tuple[T, UUID | None]]:
    if window.after is not None:
        statement = statement.where(key > window.after)
    if window.organization_id is not None:
        statement = statement.where(owner == window.organization_id)
    if window.since is not None:
        statement = statement.where(written >= window.since)
    if window.until is not None:
        statement = statement.where(written < window.until)
    statement = (
        statement.order_by(key).limit(window.limit).execution_options(populate_existing=True)
    )
    if window.lock:
        statement = statement.with_for_update(of=model)
    return [(row, organization_id) for row, organization_id in (await db.execute(statement)).all()]


async def messages(db: AsyncSession, window: Window) -> list[tuple[Message, UUID | None]]:
    """A person's turns, and every turn with parts - where an answer or a steer is kept."""
    statement = (
        select(Message, Conversation.organization_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(or_(Message.role == "user", Message.parts.is_not(None)))
        .options(
            load_only(
                Message.id,
                Message.role,
                Message.content,
                Message.model_content,
                Message.attachment_context,
                Message.parts,
            )
        )
    )
    return await _batch(
        db,
        statement,
        window=window,
        key=Message.id,
        owner=Conversation.organization_id,
        written=Message.created_at,
        model=Message,
    )


async def question_answers(db: AsyncSession, window: Window) -> list[tuple[ToolCall, UUID | None]]:
    """The recorded results of the platform's question card: what a person typed."""
    statement = (
        select(ToolCall, Conversation.organization_id)
        .join(Message, Message.id == ToolCall.message_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            ToolCall.result.is_not(None),
            ToolCall.mcp_connection_id.is_(None),
            func.coalesce(ToolCall.tool_id, ToolCall.tool_name) == ASK_USER_TOOL,
        )
        .options(load_only(ToolCall.id, ToolCall.result))
    )
    return await _batch(
        db,
        statement,
        window=window,
        key=ToolCall.id,
        owner=Conversation.organization_id,
        written=ToolCall.started_at,
        model=ToolCall,
    )


async def titles(db: AsyncSession, window: Window) -> list[tuple[Conversation, UUID | None]]:
    """Conversations with a title, which may be taken from the first thing a person typed."""
    statement = (
        select(Conversation, Conversation.organization_id)
        .where(Conversation.title.is_not(None))
        .options(load_only(Conversation.id, Conversation.title))
    )
    return await _batch(
        db,
        statement,
        window=window,
        key=Conversation.id,
        owner=Conversation.organization_id,
        written=Conversation.created_at,
        model=Conversation,
    )


async def run_manifests(db: AsyncSession, window: Window) -> list[tuple[RunManifest, UUID | None]]:
    """What each run handed its model, the person's words among it."""
    statement = select(RunManifest, RunManifest.organization_id)
    return await _batch(
        db,
        statement,
        window=window,
        key=RunManifest.id,
        owner=RunManifest.organization_id,
        written=RunManifest.created_at,
        model=RunManifest,
    )


async def paused_runs(db: AsyncSession, window: Window) -> list[tuple[AgentRun, UUID | None]]:
    """Runs that keep the state they paused in."""
    statement = (
        select(AgentRun, AgentRun.organization_id)
        .where(AgentRun.paused_state.is_not(None))
        .options(load_only(AgentRun.id, AgentRun.paused_state))
    )
    return await _batch(
        db,
        statement,
        window=window,
        key=AgentRun.id,
        owner=AgentRun.organization_id,
        written=AgentRun.created_at,
        model=AgentRun,
    )


async def approval_notes(
    db: AsyncSession, window: Window
) -> list[tuple[ToolApproval, UUID | None]]:
    """Tool approvals somebody decided with a note."""
    statement = (
        select(ToolApproval, ToolApproval.organization_id)
        .where(ToolApproval.note.is_not(None))
        .options(load_only(ToolApproval.id, ToolApproval.note))
    )
    return await _batch(
        db,
        statement,
        window=window,
        key=ToolApproval.id,
        owner=ToolApproval.organization_id,
        written=ToolApproval.created_at,
        model=ToolApproval,
    )


async def workflow_approvals(
    db: AsyncSession, window: Window
) -> list[tuple[WorkflowApproval, UUID | None]]:
    """Workflow approvals decided with a note or an approved version."""
    statement = (
        select(WorkflowApproval, WorkflowApproval.organization_id)
        .where(or_(WorkflowApproval.note.is_not(None), WorkflowApproval.final.is_not(None)))
        .options(
            load_only(
                WorkflowApproval.id,
                WorkflowApproval.node_run_id,
                WorkflowApproval.note,
                WorkflowApproval.final,
            )
        )
    )
    return await _batch(
        db,
        statement,
        window=window,
        key=WorkflowApproval.id,
        owner=WorkflowApproval.organization_id,
        written=WorkflowApproval.created_at,
        model=WorkflowApproval,
    )


async def step_attempts(
    db: AsyncSession, node_run_ids: Collection[UUID], *, lock: bool
) -> list[NodeAttempt]:
    """The recorded results of the approval steps' attempts: the step's output."""
    if not node_run_ids:
        return []
    statement = (
        select(NodeAttempt)
        .where(NodeAttempt.node_run_id.in_(node_run_ids), NodeAttempt.result.is_not(None))
        .options(load_only(NodeAttempt.id, NodeAttempt.node_run_id, NodeAttempt.result))
        .order_by(NodeAttempt.id)
        .execution_options(populate_existing=True)
    )
    if lock:
        statement = statement.with_for_update()
    return list((await db.execute(statement)).scalars().all())


async def finished_jobs(
    db: AsyncSession, window: Window, *, kinds: Collection[str]
) -> list[tuple[BackgroundJob, UUID | None]]:
    """Finished jobs of these kinds, kept until the retention sweep removes them.

    A job still queued or running is left to run on the payload it was given.
    """
    statement = (
        select(BackgroundJob, BackgroundJob.organization_id)
        .where(BackgroundJob.kind.in_(kinds), BackgroundJob.status.in_(FINISHED_JOB_STATUSES))
        .options(load_only(BackgroundJob.id, BackgroundJob.kind, BackgroundJob.payload))
    )
    return await _batch(
        db,
        statement,
        window=window,
        key=BackgroundJob.id,
        owner=BackgroundJob.organization_id,
        written=BackgroundJob.created_at,
        model=BackgroundJob,
    )


async def rewrite(
    db: AsyncSession, model: type[Clearable], row_id: UUID, values: Mapping[str, object]
) -> None:
    """Write `values` to one row, leaving its `updated_at` as it was."""
    columns = model.__table__.c
    kept = {"updated_at": columns.updated_at} if "updated_at" in columns else {}
    await db.execute(
        update(model)
        .where(columns.id == row_id)
        .values({**values, **kept})
        .execution_options(synchronize_session=False)
    )
