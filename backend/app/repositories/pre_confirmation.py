"""What an account set up before its address was confirmed.

Stateless reads and one bulk write for `app/services/pre_confirmation.py`.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization import Organization
from app.db.models.virtual_table_trigger import VirtualTableTrigger
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow
from app.db.models.workflow_exposure import WorkflowExposure


async def pause_running(db: AsyncSession, *, user_id: UUID) -> None:
    """Pause everything that would otherwise run as `user_id` on its own.

    Routines and schedules they created, workflow and table triggers that run as
    them, watches, and their own MCP connections.
    """
    await db.execute(
        update(AgentTrigger)
        .where(AgentTrigger.created_by_user_id == user_id, AgentTrigger.is_active.is_(True))
        .values(is_active=False)
    )
    await db.execute(
        update(WorkflowExposure)
        .where(
            WorkflowExposure.execution_principal_user_id == user_id,
            WorkflowExposure.is_active.is_(True),
        )
        .values(is_active=False)
    )
    await db.execute(
        update(VirtualTableTrigger)
        .where(
            VirtualTableTrigger.execution_principal_user_id == user_id,
            VirtualTableTrigger.is_active.is_(True),
        )
        .values(is_active=False)
    )
    await db.execute(
        update(Watch)
        .where(Watch.user_id == user_id, Watch.is_active.is_(True))
        .values(is_active=False)
    )
    await db.execute(
        update(McpConnection)
        .where(
            McpConnection.user_id == user_id,
            McpConnection.scope == "user",
            McpConnection.purpose == "mcp",
            McpConnection.is_enabled.is_(True),
        )
        .values(is_enabled=False)
    )
    await db.flush()


async def routines(
    db: AsyncSession, *, user_id: UUID, before: datetime
) -> list[tuple[AgentTrigger, Agent]]:
    rows = await db.execute(
        select(AgentTrigger, Agent)
        .join(Agent, Agent.id == AgentTrigger.agent_id)
        .where(AgentTrigger.created_by_user_id == user_id, AgentTrigger.created_at < before)
        .order_by(AgentTrigger.created_at)
    )
    return [(trigger, agent) for trigger, agent in rows.all()]


async def workflow_triggers(
    db: AsyncSession, *, user_id: UUID, before: datetime
) -> list[tuple[WorkflowExposure, Workflow]]:
    rows = await db.execute(
        select(WorkflowExposure, Workflow)
        .join(Workflow, Workflow.id == WorkflowExposure.workflow_id)
        .where(
            WorkflowExposure.execution_principal_user_id == user_id,
            WorkflowExposure.created_at < before,
        )
        .order_by(WorkflowExposure.created_at)
    )
    return [(exposure, workflow) for exposure, workflow in rows.all()]


async def table_triggers(
    db: AsyncSession, *, user_id: UUID, before: datetime
) -> list[tuple[VirtualTableTrigger, Workflow]]:
    rows = await db.execute(
        select(VirtualTableTrigger, Workflow)
        .join(Workflow, Workflow.id == VirtualTableTrigger.workflow_id)
        .where(
            VirtualTableTrigger.execution_principal_user_id == user_id,
            VirtualTableTrigger.created_at < before,
        )
        .order_by(VirtualTableTrigger.created_at)
    )
    return [(trigger, workflow) for trigger, workflow in rows.all()]


async def watches(db: AsyncSession, *, user_id: UUID, before: datetime) -> list[Watch]:
    rows = await db.execute(
        select(Watch)
        .where(Watch.user_id == user_id, Watch.created_at < before)
        .order_by(Watch.created_at)
    )
    return list(rows.scalars())


async def mcp_connections(
    db: AsyncSession, *, user_id: UUID, before: datetime
) -> list[McpConnection]:
    """Their own connections, and the organizations' connections they added."""
    rows = await db.execute(
        select(McpConnection)
        .where(
            McpConnection.purpose == "mcp",
            McpConnection.created_at < before,
            (
                (McpConnection.scope == "user") & (McpConnection.user_id == user_id)
                | (McpConnection.scope == "org") & (McpConnection.created_by_user_id == user_id)
            ),
        )
        .order_by(McpConnection.created_at)
    )
    return list(rows.scalars())


async def agents(db: AsyncSession, *, user_id: UUID, before: datetime) -> list[Agent]:
    rows = await db.execute(
        select(Agent)
        .where(Agent.created_by_user_id == user_id, Agent.created_at < before)
        .order_by(Agent.created_at)
    )
    return list(rows.scalars())


async def organizations(db: AsyncSession, *, user_id: UUID, before: datetime) -> list[Organization]:
    rows = await db.execute(
        select(Organization)
        .where(
            Organization.created_by_user_id == user_id,
            Organization.created_at < before,
            Organization.is_personal.is_(False),
        )
        .order_by(Organization.created_at)
    )
    return list(rows.scalars())
