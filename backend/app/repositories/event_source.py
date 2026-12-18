"""Database operations for source admission and independent subscriber receipts."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Select, String, and_, cast, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.permissions import Scope
from app.db.models.agent import Agent
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.background_job import BackgroundJob
from app.db.models.event_source import (
    EventDelivery,
    EventDispatch,
    EventSource,
    EventSourceCredential,
    EventSubscription,
)
from app.db.models.organization import Organization
from app.db.models.workflow import Workflow
from app.db.models.workflow_exposure import WorkflowExposure


async def get(
    db: AsyncSession, source_id: UUID, *, organization_id: UUID | None = None, lock: bool = False
) -> EventSource | None:
    query = select(EventSource).where(EventSource.id == source_id)
    if organization_id is not None:
        query = query.where(EventSource.organization_id == organization_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await db.scalar(query)


def listing_select(
    *,
    organization_id: UUID,
) -> Select[EventSource]:
    """Product-only `Select` for event-source listing (no visibility authz).

    Pair with `AuthorizationService.filter_query(principal, Action.EVENT_SOURCES_VIEW, q)`.
    """
    return (
        select(EventSource)
        .where(EventSource.organization_id == organization_id)
        .order_by(EventSource.name, EventSource.id)
    )


async def page_listing(
    db: AsyncSession,
    query: Select[EventSource],
    *,
    skip: int,
    limit: int,
) -> tuple[list[EventSource], int]:
    """Page and count an already-scoped event-source listing `Select`."""
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    result = await db.execute(query.offset(skip).limit(limit))
    return list(result.scalars().all()), total


async def list_sources(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    scope: Scope,
    shared_ids: list[UUID] | None,
    skip: int,
    limit: int,
) -> tuple[list[EventSource], int]:
    where = [EventSource.organization_id == organization_id]
    if shared_ids is not None:
        visible = [EventSource.id.in_(shared_ids)]
        if scope in (Scope.OWN, Scope.TEAM, Scope.SHARED):
            visible.append(EventSource.owner_user_id == user_id)
        if scope in (Scope.SHARED, Scope.TEAM):
            visible.append(EventSource.visibility == "org")
        where.append(or_(*visible))
    total = await db.scalar(select(func.count()).select_from(EventSource).where(*where))
    result = await db.scalars(
        select(EventSource)
        .where(*where)
        .order_by(EventSource.name, EventSource.id)
        .offset(skip)
        .limit(limit)
    )
    return list(result.all()), total or 0


async def save[R: EventSource | EventSourceCredential | EventSubscription | EventDispatch](
    db: AsyncSession, row: R
) -> R:
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


async def credential(
    db: AsyncSession, secret_id: UUID, *, organization_id: UUID
) -> EventSourceCredential | None:
    return await db.scalar(
        select(EventSourceCredential)
        .where(
            EventSourceCredential.id == secret_id,
            EventSourceCredential.organization_id == organization_id,
        )
        .execution_options(populate_existing=True)
    )


async def subscriptions(
    db: AsyncSession, source_id: UUID, *, organization_id: UUID, for_dispatch: bool = False
) -> list[EventSubscription]:
    query = select(EventSubscription).where(
        EventSubscription.source_id == source_id,
        EventSubscription.organization_id == organization_id,
    )
    if for_dispatch:
        # Keep the referenced rows through receipt commit while allowing non-key updates.
        query = query.with_for_update(read=True, key_share=True)
    return list((await db.scalars(query)).all())


async def unbind(db: AsyncSession, *, exposure_id: UUID) -> None:
    await db.execute(delete(EventSubscription).where(EventSubscription.exposure_id == exposure_id))
    await db.flush()


async def delete_source(db: AsyncSession, row: EventSource) -> None:
    secret_id = row.secret_id
    await db.delete(row)
    await db.flush()
    await db.execute(
        delete(EventSourceCredential).where(
            EventSourceCredential.id == secret_id,
            EventSourceCredential.organization_id == row.organization_id,
        )
    )


async def admit(db: AsyncSession, delivery: EventDelivery) -> bool:
    """One insert claims an external ID concurrently; NULL IDs never deduplicate."""
    result = await db.scalar(
        insert(EventDelivery)
        .values(
            id=delivery.id,
            organization_id=delivery.organization_id,
            source_id=delivery.source_id,
            external_id=delivery.external_id,
            body=delivery.body,
            headers=delivery.headers,
        )
        .on_conflict_do_nothing(constraint="uq_event_delivery_source_external")
        .returning(EventDelivery.id)
    )
    return result is not None


async def dispatch(
    db: AsyncSession, dispatch_id: UUID, *, organization_id: UUID, lock: bool = True
) -> EventDispatch | None:
    query = select(EventDispatch).where(
        EventDispatch.id == dispatch_id, EventDispatch.organization_id == organization_id
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await db.scalar(query)


async def lock_dispatch_routine(
    db: AsyncSession, *, subscription_id: UUID, organization_id: UUID
) -> None:
    await db.scalar(
        select(AgentTrigger.id)
        .join(EventSubscription, EventSubscription.trigger_id == AgentTrigger.id)
        .where(
            EventSubscription.id == subscription_id,
            EventSubscription.organization_id == organization_id,
        )
        .with_for_update(of=AgentTrigger)
    )


async def delivery(
    db: AsyncSession, delivery_id: UUID, *, organization_id: UUID, source_id: UUID | None = None
) -> EventDelivery | None:
    query = select(EventDelivery).where(
        EventDelivery.id == delivery_id, EventDelivery.organization_id == organization_id
    )
    if source_id is not None:
        query = query.where(EventDelivery.source_id == source_id)
    return await db.scalar(query)


async def delivery_dispatches(
    db: AsyncSession, *, delivery_id: UUID, organization_id: UUID
) -> list[EventDispatch]:
    rows = await db.scalars(
        select(EventDispatch)
        .where(
            EventDispatch.delivery_id == delivery_id,
            EventDispatch.organization_id == organization_id,
        )
        .order_by(EventDispatch.created_at, EventDispatch.id)
    )
    return list(rows.all())


@dataclass(frozen=True, slots=True)
class DeliverySummary:
    id: UUID
    received_at: datetime
    pending: int
    admitted: int
    skipped: int
    failed: int


async def recent_deliveries(
    db: AsyncSession, *, source_id: UUID, organization_id: UUID, limit: int
) -> list[DeliverySummary]:
    # Limit receipts before counting dispatches, and never load payload or header columns.
    recent = aliased(
        EventDelivery,
        select(EventDelivery.id, EventDelivery.organization_id, EventDelivery.created_at)
        .where(
            EventDelivery.source_id == source_id, EventDelivery.organization_id == organization_id
        )
        .order_by(EventDelivery.created_at.desc(), EventDelivery.id.desc())
        .limit(limit)
        .subquery(),
    )
    rows = await db.execute(
        select(
            recent.id,
            recent.created_at,
            func.count().filter(EventDispatch.status == "pending"),
            func.count().filter(EventDispatch.status == "admitted"),
            func.count().filter(EventDispatch.status == "skipped"),
            func.count().filter(EventDispatch.status == "failed"),
        )
        .outerjoin(
            EventDispatch,
            and_(
                EventDispatch.delivery_id == recent.id,
                EventDispatch.organization_id == recent.organization_id,
            ),
        )
        .group_by(recent.id, recent.created_at)
        .order_by(recent.created_at.desc(), recent.id.desc())
    )
    return [DeliverySummary(*row) for row in rows]


async def subscription(
    db: AsyncSession, subscription_id: UUID, *, organization_id: UUID
) -> EventSubscription | None:
    return await db.scalar(
        select(EventSubscription).where(
            EventSubscription.id == subscription_id,
            EventSubscription.organization_id == organization_id,
        )
    )


async def clear_terminal_payloads(db: AsyncSession, *, before: datetime) -> None:
    """Keep payloads while any dispatch still needs them; terminal copies expire."""
    pending = exists(
        select(EventDispatch.id).where(
            EventDispatch.delivery_id == EventDelivery.id, EventDispatch.status == "pending"
        )
    )
    await db.execute(
        update(EventDelivery)
        .where(EventDelivery.created_at < before, ~pending, EventDelivery.body.is_not(None))
        .values(body=None, headers={})
    )


async def target_subscription(
    db: AsyncSession, *, trigger_id: UUID | None = None, exposure_id: UUID | None = None
) -> EventSubscription | None:
    target = (
        EventSubscription.trigger_id == trigger_id
        if trigger_id
        else EventSubscription.exposure_id == exposure_id
    )
    return await db.scalar(select(EventSubscription).where(target))


async def settle_abandoned_dispatches(db: AsyncSession, *, before: datetime) -> None:
    """Terminal or already-purged jobs cannot keep a payload forever; live jobs can."""
    live_job = exists(
        select(BackgroundJob.id).where(
            BackgroundJob.kind == "dispatch-source-event",
            BackgroundJob.organization_id == EventDispatch.organization_id,
            BackgroundJob.payload["dispatch_id"].astext == cast(EventDispatch.id, String),
            BackgroundJob.status.in_(("queued", "running")),
        )
    )
    await db.execute(
        update(EventDispatch)
        .where(EventDispatch.status == "pending", EventDispatch.created_at < before, ~live_job)
        .values(status="failed", error_code="DISPATCH_JOB_TERMINAL", completed_at=datetime.now(UTC))
    )


async def list_active_owned_by(db: AsyncSession, *, user_id: UUID) -> list[tuple[EventSource, str]]:
    """The active sources one person owns, in every organization, with its name."""
    result = await db.execute(
        select(EventSource, Organization.name)
        .join(Organization, Organization.id == EventSource.organization_id)
        .where(EventSource.owner_user_id == user_id, EventSource.is_active.is_(True))
        .order_by(EventSource.created_at.desc())
    )
    return [(source, name) for source, name in result.all()]


async def deactivate_owned_by(db: AsyncSession, *, user_id: UUID) -> list[UUID]:
    """Stop every source one person owns from admitting deliveries, in every
    organization, and return the organization of each."""
    result = await db.execute(
        update(EventSource)
        .where(EventSource.owner_user_id == user_id)
        .values(is_active=False, stopped_at=datetime.now(UTC))
        .returning(EventSource.organization_id)
    )
    stopped = list(result.scalars().all())
    await db.flush()
    return stopped


async def routines_fed_by_others(
    db: AsyncSession, *, user_id: UUID
) -> list[tuple[AgentTrigger, str, str, str]]:
    """One person's running routines that act as them and are fed by a source
    somebody else owns, with the agent's, the source's and the organization's names."""
    result = await db.execute(
        select(AgentTrigger, Agent.name, EventSource.name, Organization.name)
        .join(EventSource, EventSource.id == AgentTrigger.source_id)
        .join(Agent, Agent.id == AgentTrigger.agent_id)
        .join(Organization, Organization.id == AgentTrigger.organization_id)
        .where(
            AgentTrigger.created_by_user_id == user_id,
            AgentTrigger.runs_as_creator.is_(True),
            AgentTrigger.is_active.is_(True),
            EventSource.owner_user_id.is_distinct_from(user_id),
        )
        .order_by(AgentTrigger.created_at.desc())
    )
    return [(trigger, agent, source, org) for trigger, agent, source, org in result.all()]


async def workflows_fed_by_others(
    db: AsyncSession, *, user_id: UUID
) -> list[tuple[WorkflowExposure, str, str, str]]:
    """The running workflow triggers that run as one person and are fed by a source
    somebody else owns, with the workflow's, the source's and the organization's names."""
    result = await db.execute(
        select(WorkflowExposure, Workflow.name, EventSource.name, Organization.name)
        .join(EventSource, EventSource.id == WorkflowExposure.source_id)
        .join(Workflow, Workflow.id == WorkflowExposure.workflow_id)
        .join(Organization, Organization.id == WorkflowExposure.organization_id)
        .where(
            WorkflowExposure.execution_principal_user_id == user_id,
            WorkflowExposure.is_active.is_(True),
            EventSource.owner_user_id.is_distinct_from(user_id),
        )
        .order_by(WorkflowExposure.created_at.desc())
    )
    return [(exposure, flow, source, org) for exposure, flow, source, org in result.all()]
