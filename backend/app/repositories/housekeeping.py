"""Housekeeping findings, keeps and snoozes, and the reads the rules are built on."""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import ColumnElement, and_, delete, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent, AgentKind, AgentStatus
from app.db.models.agent_run import AgentRun
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.housekeeping import HousekeepingFinding, HousekeepingKeep, HousekeepingSnooze
from app.db.models.resource_last_use import ResourceLastUse
from app.db.models.watch import Watch
from app.db.models.workflow import Workflow, WorkflowStatus
from app.db.models.workflow_run import WorkflowRetainedSpend, WorkflowRun

type HousekeepingResource = Agent | Workflow | AgentTrigger | Watch

RESOURCE_MODELS: dict[str, type[HousekeepingResource]] = {
    "agent": Agent,
    "workflow": Workflow,
    "routine": AgentTrigger,
    "watch": Watch,
}


def _never_used_agent() -> ColumnElement[bool]:
    return ~exists().where(
        ResourceLastUse.organization_id == Agent.organization_id,
        ResourceLastUse.resource_type == "agent",
        ResourceLastUse.resource_id == Agent.id,
        ResourceLastUse.last_used_at.is_not(None),
    )


async def archived_before(
    db: AsyncSession, *, organization_id: UUID, resource_type: str, cutoff: datetime
) -> list[tuple[UUID, datetime, UUID | None]]:
    """Resources of one type archived at or before `cutoff`: id, archived at, owner.

    The owner is set for a personal resource only. An agent with any recorded use
    is left out, so its history is never offered for deletion. A one-off routine
    ends by itself and is not a routine somebody keeps.
    """
    if resource_type == "watch":
        watches = await db.execute(
            select(Watch.id, Watch.archived_at, Watch.user_id).where(
                Watch.organization_id == organization_id, Watch.archived_at <= cutoff
            )
        )
        return [(row[0], row[1], row[2]) for row in watches.all() if row[1] is not None]
    if resource_type == "routine":
        statement = select(AgentTrigger.id, AgentTrigger.archived_at).where(
            AgentTrigger.organization_id == organization_id,
            AgentTrigger.archived_at <= cutoff,
            AgentTrigger.one_shot.is_(False),
        )
    elif resource_type == "workflow":
        statement = select(Workflow.id, Workflow.archived_at).where(
            Workflow.organization_id == organization_id,
            Workflow.status == WorkflowStatus.ARCHIVED.value,
            Workflow.archived_at <= cutoff,
        )
    else:
        statement = select(Agent.id, Agent.archived_at).where(
            Agent.organization_id == organization_id,
            Agent.kind == AgentKind.AGENT.value,
            Agent.status == AgentStatus.ARCHIVED.value,
            Agent.archived_at <= cutoff,
            _never_used_agent(),
        )
    rows = (await db.execute(statement)).all()
    return [(row[0], row[1], None) for row in rows if row[1] is not None]


async def unpublished_agent_drafts(
    db: AsyncSession, *, organization_id: UUID, cutoff: datetime
) -> list[tuple[UUID, datetime]]:
    """Agents never published, never used, created at or before `cutoff`."""
    rows = (
        await db.execute(
            select(Agent.id, Agent.created_at).where(
                Agent.organization_id == organization_id,
                Agent.kind == AgentKind.AGENT.value,
                Agent.status == AgentStatus.DRAFT.value,
                Agent.current_version_id.is_(None),
                Agent.created_at <= cutoff,
                _never_used_agent(),
            )
        )
    ).all()
    return [(row[0], row[1]) for row in rows]


async def resources(
    db: AsyncSession, *, organization_id: UUID, resource_type: str, ids: Sequence[UUID]
) -> list[HousekeepingResource]:
    """The rows of one resource type in this organization, for an access check."""
    if not ids:
        return []
    model = RESOURCE_MODELS[resource_type]
    result = await db.execute(
        select(model).where(model.organization_id == organization_id, model.id.in_(ids))
    )
    return list(result.scalars().all())


async def spend_since(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
    since: datetime,
) -> Decimal:
    """What the agent runs of one agent, routine or watch have cost since `since`."""
    owner: ColumnElement[bool]
    if resource_type == "agent":
        owner = AgentRun.agent_id == resource_id
    elif resource_type == "routine":
        owner = AgentRun.trigger_id == resource_id
    else:
        owner = and_(AgentRun.routine_kind == "watch", AgentRun.routine_origin_id == resource_id)
    statement = select(func.coalesce(func.sum(AgentRun.cost_usd), 0)).where(
        AgentRun.organization_id == organization_id, owner, AgentRun.started_at >= since
    )
    return Decimal((await db.execute(statement)).scalar_one())


async def last_workflow_run(
    db: AsyncSession, *, organization_id: UUID, workflow_id: UUID
) -> datetime | None:
    """When the workflow last started a run on record, or one retention kept the cost of."""
    live = (
        select(func.max(WorkflowRun.started_at))
        .where(
            WorkflowRun.organization_id == organization_id,
            WorkflowRun.workflow_id == workflow_id,
        )
        .scalar_subquery()
    )
    retained = (
        select(func.max(WorkflowRetainedSpend.admitted_at))
        .where(
            WorkflowRetainedSpend.organization_id == organization_id,
            WorkflowRetainedSpend.workflow_id == workflow_id,
        )
        .scalar_subquery()
    )
    return await db.scalar(select(func.greatest(live, retained)))


async def routines_of_agent(
    db: AsyncSession, *, organization_id: UUID, agent_id: UUID
) -> list[AgentTrigger]:
    """The agent's routines that are not archived, which stop with it."""
    result = await db.execute(
        select(AgentTrigger)
        .where(
            AgentTrigger.organization_id == organization_id,
            AgentTrigger.agent_id == agent_id,
            AgentTrigger.archived_at.is_(None),
        )
        .order_by(AgentTrigger.created_at)
    )
    return list(result.scalars().all())


async def open_findings(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str | None = None,
    resource_id: UUID | None = None,
    rule: str | None = None,
) -> list[HousekeepingFinding]:
    """Open findings of an organization, oldest first, optionally narrowed."""
    statement = select(HousekeepingFinding).where(
        HousekeepingFinding.organization_id == organization_id,
        HousekeepingFinding.closed_at.is_(None),
    )
    if resource_type is not None:
        statement = statement.where(HousekeepingFinding.resource_type == resource_type)
    if resource_id is not None:
        statement = statement.where(HousekeepingFinding.resource_id == resource_id)
    if rule is not None:
        statement = statement.where(HousekeepingFinding.rule == rule)
    result = await db.execute(
        statement.order_by(HousekeepingFinding.first_seen_at, HousekeepingFinding.id)
    )
    return list(result.scalars().all())


async def get_open_finding(
    db: AsyncSession, finding_id: UUID, *, organization_id: UUID
) -> HousekeepingFinding | None:
    result = await db.execute(
        select(HousekeepingFinding).where(
            HousekeepingFinding.id == finding_id,
            HousekeepingFinding.organization_id == organization_id,
            HousekeepingFinding.closed_at.is_(None),
        )
    )
    return result.scalar_one_or_none()


async def add_finding(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
    rule: str,
    reason_key: str,
    params: dict[str, JsonValue],
    estimated_monthly_usd: Decimal | None,
    owner_user_id: UUID | None,
    evidence_as_of: datetime,
    now: datetime,
) -> HousekeepingFinding:
    finding = HousekeepingFinding(
        organization_id=organization_id,
        resource_type=resource_type,
        resource_id=resource_id,
        rule=rule,
        reason_key=reason_key,
        params=params,
        estimated_monthly_usd=estimated_monthly_usd,
        owner_user_id=owner_user_id,
        evidence_as_of=evidence_as_of,
        first_seen_at=now,
        computed_at=now,
    )
    db.add(finding)
    await db.flush()
    await db.refresh(finding)
    return finding


async def update_finding(
    db: AsyncSession, *, finding: HousekeepingFinding, update_data: dict[str, object]
) -> HousekeepingFinding:
    for field, value in update_data.items():
        setattr(finding, field, value)
    await db.flush()
    await db.refresh(finding)
    return finding


def _active_keep(now: datetime) -> ColumnElement[bool]:
    return and_(
        HousekeepingKeep.revoked_at.is_(None),
        or_(HousekeepingKeep.expires_at.is_(None), HousekeepingKeep.expires_at > now),
    )


async def active_keeps(
    db: AsyncSession, *, organization_id: UUID, now: datetime
) -> list[HousekeepingKeep]:
    result = await db.execute(
        select(HousekeepingKeep).where(
            HousekeepingKeep.organization_id == organization_id, _active_keep(now)
        )
    )
    return list(result.scalars().all())


async def unrevoked_keep(
    db: AsyncSession, *, organization_id: UUID, resource_type: str, resource_id: UUID
) -> HousekeepingKeep | None:
    """The keep holding the resource's slot, expired or not, locked for a change."""
    result = await db.execute(
        select(HousekeepingKeep)
        .where(
            HousekeepingKeep.organization_id == organization_id,
            HousekeepingKeep.resource_type == resource_type,
            HousekeepingKeep.resource_id == resource_id,
            HousekeepingKeep.revoked_at.is_(None),
        )
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def get_keep(
    db: AsyncSession, keep_id: UUID, *, organization_id: UUID
) -> HousekeepingKeep | None:
    result = await db.execute(
        select(HousekeepingKeep)
        .where(HousekeepingKeep.id == keep_id, HousekeepingKeep.organization_id == organization_id)
        .with_for_update()
    )
    return result.scalar_one_or_none()


async def create_keep(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
    decided_by_user_id: UUID,
    reason: str,
    note: str | None,
    expires_at: datetime | None,
) -> HousekeepingKeep:
    keep = HousekeepingKeep(
        organization_id=organization_id,
        resource_type=resource_type,
        resource_id=resource_id,
        decided_by_user_id=decided_by_user_id,
        reason=reason,
        note=note,
        expires_at=expires_at,
    )
    db.add(keep)
    await db.flush()
    await db.refresh(keep)
    return keep


async def revoke_keep(
    db: AsyncSession, *, keep: HousekeepingKeep, revoked_by_user_id: UUID | None, now: datetime
) -> HousekeepingKeep:
    keep.revoked_at = now
    keep.revoked_by_user_id = revoked_by_user_id
    await db.flush()
    await db.refresh(keep)
    return keep


async def snoozes(
    db: AsyncSession, *, user_id: UUID, finding_ids: Sequence[UUID], now: datetime
) -> dict[UUID, datetime]:
    """Until when this person snoozed each of these findings, for those still snoozed."""
    if not finding_ids:
        return {}
    result = await db.execute(
        select(HousekeepingSnooze.finding_id, HousekeepingSnooze.until).where(
            HousekeepingSnooze.user_id == user_id,
            HousekeepingSnooze.finding_id.in_(finding_ids),
            HousekeepingSnooze.until > now,
        )
    )
    return {row[0]: row[1] for row in result.all()}


async def set_snooze(
    db: AsyncSession, *, user_id: UUID, finding_id: UUID, organization_id: UUID, until: datetime
) -> HousekeepingSnooze:
    await db.execute(
        insert(HousekeepingSnooze)
        .values(
            user_id=user_id, finding_id=finding_id, organization_id=organization_id, until=until
        )
        .on_conflict_do_update(
            index_elements=[HousekeepingSnooze.user_id, HousekeepingSnooze.finding_id],
            set_={"until": until},
        )
    )
    result = await db.execute(
        select(HousekeepingSnooze)
        .where(HousekeepingSnooze.user_id == user_id, HousekeepingSnooze.finding_id == finding_id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def delete_snooze(db: AsyncSession, *, user_id: UUID, finding_id: UUID) -> bool:
    result = await db.execute(
        delete(HousekeepingSnooze).where(
            HousekeepingSnooze.user_id == user_id, HousekeepingSnooze.finding_id == finding_id
        )
    )
    await db.flush()
    return bool(getattr(result, "rowcount", 0))
