"""The rows behind a person's agent presence: their pins, and their runs worth showing."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.models.agent import Agent, AgentKind, AgentStatus
from app.db.models.agent_pin import AgentPin
from app.db.models.agent_run import AgentRun, ApprovalStatus, RunSurface, ToolApproval
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.db.models.project import Project
from app.repositories.agent_run import background_work
from app.repositories.conversation_member import sources_visible
from app.repositories.organization import rooms_allowed


@dataclass(frozen=True)
class PresenceRunRow:
    """One run, with the names a sidebar shows for where it happens."""

    run: AgentRun
    conversation_title: str | None
    trigger_name: str | None
    parent_agent_id: UUID | None
    project_id: UUID | None = None
    project_name: str | None = None


@dataclass(frozen=True)
class PendingCallKind:
    """What decides who may answer a parked call of a run."""

    run_id: UUID
    always_asks: bool
    platform_call: bool
    person_may_answer: bool


async def pinned_agent_ids(db: AsyncSession, *, user_id: UUID) -> list[UUID]:
    """This person's pinned agents, oldest pin first."""
    result = await db.execute(
        select(AgentPin.agent_id).where(AgentPin.user_id == user_id).order_by(AgentPin.created_at)
    )
    return list(result.scalars().all())


async def set_pin(db: AsyncSession, *, user_id: UUID, agent_id: UUID, pinned: bool) -> None:
    """Pin or unpin one agent for one person; repeating either is the same state."""
    if pinned:
        await db.execute(
            pg_insert(AgentPin)
            .values(user_id=user_id, agent_id=agent_id)
            .on_conflict_do_nothing(index_elements=["user_id", "agent_id"])
        )
    else:
        await db.execute(
            delete(AgentPin).where(AgentPin.user_id == user_id, AgentPin.agent_id == agent_id)
        )
    await db.flush()


def _own_agent_runs(organization_id: UUID, user_id: UUID) -> list[ColumnElement[bool]]:
    """Runs this person started or set going, of the organization's own agents.

    Not an eval case, not a test from the builder, not a platform agent at work or
    the platform looking after the person: those are nobody's errand.
    """
    return [
        AgentRun.organization_id == organization_id,
        AgentRun.user_id == user_id,
        AgentRun.initiated_by_publisher_fallback.is_(False),
        AgentRun.is_test.is_(False),
        AgentRun.surface != RunSurface.EVAL.value,
        ~background_work(),
        sources_visible(AgentRun.source_room_ids, organization_id, user_id),
        # A run can outlive its speaker's membership and even its room.
        or_(
            AgentRun.was_in_room.is_(False),
            AgentRun.conversation_id.in_(
                select(ConversationMember.conversation_id).where(
                    ConversationMember.organization_id == organization_id,
                    ConversationMember.user_id == user_id,
                    rooms_allowed(organization_id),
                )
            ),
        ),
        AgentRun.agent_id.in_(
            select(Agent.id).where(
                Agent.organization_id == organization_id, Agent.kind == AgentKind.AGENT.value
            )
        ),
    ]


async def presence_runs(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    active: Collection[str],
    ended: Collection[str],
    ended_since: datetime,
    limit: int,
) -> list[PresenceRunRow]:
    """This person's runs in an `active` status, and those in an `ended` one since a moment.

    Active runs first, then newest first, bounded by `limit`: a run still waiting
    for an answer must not fall off the end behind newer runs that have ended. An
    ended run counts only when it has a conversation, because opening that
    conversation is what settles it.
    """
    parent = aliased(AgentRun)
    result = await db.execute(
        select(
            AgentRun,
            Conversation.title,
            AgentTrigger.name,
            parent.agent_id,
            Project.id,
            Project.name,
        )
        .outerjoin(Conversation, Conversation.id == AgentRun.conversation_id)
        .outerjoin(Project, Project.id == Conversation.project_id)
        .outerjoin(AgentTrigger, AgentTrigger.id == AgentRun.trigger_id)
        .outerjoin(parent, parent.id == AgentRun.parent_run_id)
        .where(
            *_own_agent_runs(organization_id, user_id),
            or_(
                AgentRun.status.in_(list(active)),
                and_(
                    AgentRun.status.in_(list(ended)),
                    AgentRun.ended_at >= ended_since,
                    AgentRun.conversation_id.is_not(None),
                ),
            ),
        )
        .order_by(AgentRun.status.in_(list(active)).desc(), AgentRun.created_at.desc())
        .limit(limit)
    )
    return [
        PresenceRunRow(
            run=run,
            conversation_title=title,
            trigger_name=name,
            parent_agent_id=pid,
            project_id=project_id,
            project_name=project_name,
        )
        for run, title, name, pid, project_id, project_name in result.all()
    ]


async def pending_call_kinds(
    db: AsyncSession, *, organization_id: UUID, run_ids: Collection[UUID]
) -> list[PendingCallKind]:
    """Each kind of call that any of these runs still waits on a decision for."""
    if not run_ids:
        return []
    result = await db.execute(
        select(
            ToolApproval.run_id,
            ToolApproval.always_asks,
            ToolApproval.platform_call,
            ToolApproval.person_may_answer,
        )
        .where(
            ToolApproval.organization_id == organization_id,
            ToolApproval.run_id.in_(list(run_ids)),
            ToolApproval.mcp_app_tool_call_id.is_(None),
            ToolApproval.status == ApprovalStatus.PENDING.value,
        )
        .distinct()
    )
    return [
        PendingCallKind(
            run_id=run_id,
            always_asks=always_asks,
            platform_call=platform_call,
            person_may_answer=person_may_answer,
        )
        for run_id, always_asks, platform_call, person_may_answer in result.all()
    ]


async def recent_agent_ids(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, since: datetime, limit: int
) -> list[UUID]:
    """The agents this person ran most recently since a moment, latest first."""
    latest = func.max(AgentRun.created_at)
    result = await db.execute(
        select(AgentRun.agent_id)
        .where(
            *_own_agent_runs(organization_id, user_id),
            AgentRun.created_at >= since,
            AgentRun.parent_run_id.is_(None),
        )
        .group_by(AgentRun.agent_id)
        .order_by(latest.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def own_agent_ids(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, since: datetime, limit: int
) -> list[UUID]:
    """The agents this person made and edited since a moment, drafts too, latest first.

    A draft has never run, so nothing else would bring it to the person's list.
    """
    touched = func.coalesce(Agent.updated_at, Agent.created_at)
    result = await db.execute(
        select(Agent.id)
        .where(
            Agent.organization_id == organization_id,
            Agent.created_by_user_id == user_id,
            Agent.kind == AgentKind.AGENT.value,
            Agent.status != AgentStatus.ARCHIVED.value,
            touched >= since,
        )
        .order_by(touched.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def last_conversations(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, agent_ids: Collection[UUID]
) -> dict[UUID, UUID]:
    """This person's latest open conversation with each agent, by agent.

    Read from their own top-level runs: the chat a run answered in is the chat
    they had with that agent, whoever else it admitted.
    """
    if not agent_ids:
        return {}
    result = await db.execute(
        select(AgentRun.agent_id, AgentRun.conversation_id)
        .join(Conversation, Conversation.id == AgentRun.conversation_id)
        .where(
            *_own_agent_runs(organization_id, user_id),
            AgentRun.agent_id.in_(list(agent_ids)),
            AgentRun.parent_run_id.is_(None),
            Conversation.user_id == user_id,
            Conversation.is_archived.is_(False),
        )
        .distinct(AgentRun.agent_id)
        .order_by(AgentRun.agent_id, AgentRun.created_at.desc())
    )
    return {
        agent_id: conversation_id
        for agent_id, conversation_id in result.all()
        if conversation_id is not None
    }


async def last_active(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, agent_ids: Collection[UUID]
) -> dict[UUID, datetime]:
    """When each agent last ran for this person, from their own top-level runs, by agent."""
    if not agent_ids:
        return {}
    result = await db.execute(
        select(AgentRun.agent_id, func.max(AgentRun.created_at))
        .where(
            *_own_agent_runs(organization_id, user_id),
            AgentRun.agent_id.in_(list(agent_ids)),
            AgentRun.parent_run_id.is_(None),
        )
        .group_by(AgentRun.agent_id)
    )
    return {agent_id: at for agent_id, at in result.all() if at is not None}


async def answer_heads(
    db: AsyncSession, *, run_ids: Collection[UUID], length: int
) -> dict[UUID, str]:
    """The start of each run's last answer, at most `length` characters, by run.

    Only the start is read: a sidebar shows one line of it.
    """
    if not run_ids:
        return {}
    result = await db.execute(
        select(Message.run_id, func.left(Message.content, length))
        .where(Message.run_id.in_(list(run_ids)), Message.role == "assistant")
        .distinct(Message.run_id)
        .order_by(Message.run_id, Message.ordinal.desc())
    )
    return {run_id: head for run_id, head in result.all() if run_id is not None}
