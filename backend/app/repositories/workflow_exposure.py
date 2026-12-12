"""Workflow exposures and their webhook deliveries (#1792)."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.organization import Organization
from app.db.models.workflow import Workflow
from app.db.models.workflow_exposure import (
    ExposureAdapter,
    WorkflowExposure,
    WorkflowWebhookDelivery,
)

# The advisory-lock namespace one webhook delivery id is serialized under, apart
# from the admission locks' own (`workflow_run._ORG_ADMISSION_LOCK_NAMESPACE`).
_DELIVERY_LOCK_NAMESPACE = 1792
# Signed-copy locks get their own: a delivery id is the sender's to choose, so in a shared
# namespace one could name another request's signed copy and the two would take each
# other's locks in opposite order.
_SIGNED_COPY_LOCK_NAMESPACE = 1793


async def create(db: AsyncSession, **fields: Any) -> WorkflowExposure:
    exposure = WorkflowExposure(**fields)
    db.add(exposure)
    await db.flush()
    await db.refresh(exposure)
    return exposure


async def get(
    db: AsyncSession,
    exposure_id: UUID,
    *,
    organization_id: UUID,
    workflow_id: UUID,
    for_update: bool = False,
) -> WorkflowExposure | None:
    """One exposure of one workflow, in one organization."""
    query = select(WorkflowExposure).where(
        WorkflowExposure.id == exposure_id,
        WorkflowExposure.organization_id == organization_id,
        WorkflowExposure.workflow_id == workflow_id,
    )
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await db.scalar(query)


async def active_by_workflow(
    db: AsyncSession, *, organization_id: UUID, workflow_ids: list[UUID]
) -> dict[UUID, bool]:
    """Whether each of these workflows' row is on, for those that have one."""
    if not workflow_ids:
        return {}
    result = await db.execute(
        select(WorkflowExposure.workflow_id, WorkflowExposure.is_active).where(
            WorkflowExposure.organization_id == organization_id,
            WorkflowExposure.workflow_id.in_(workflow_ids),
        )
    )
    states: dict[UUID, bool] = {}
    for row in result.all():
        states[row.workflow_id] = states.get(row.workflow_id, False) or row.is_active
    return states


async def list_for_workflow(
    db: AsyncSession, *, workflow_id: UUID, organization_id: UUID
) -> list[WorkflowExposure]:
    """All registered entries, in stable creation order."""
    result = await db.execute(
        select(WorkflowExposure)
        .where(
            WorkflowExposure.workflow_id == workflow_id,
            WorkflowExposure.organization_id == organization_id,
        )
        .order_by(WorkflowExposure.created_at, WorkflowExposure.id)
    )
    return list(result.scalars())


async def get_for_workflow(
    db: AsyncSession, *, workflow_id: UUID, organization_id: UUID, adapter: str | None = None
) -> WorkflowExposure | None:
    """One kind's registration, or the oldest for the legacy single-entry endpoint."""
    query = select(WorkflowExposure).where(
        WorkflowExposure.workflow_id == workflow_id,
        WorkflowExposure.organization_id == organization_id,
    )
    if adapter is not None:
        query = query.where(WorkflowExposure.adapter == adapter)
    result = await db.execute(
        query.order_by(WorkflowExposure.created_at, WorkflowExposure.id).limit(1)
    )
    return result.scalar_one_or_none()


async def get_by_id(db: AsyncSession, exposure_id: UUID) -> WorkflowExposure | None:
    """An exposure by id alone, for a webhook delivery - which carries no tenant
    header and is authenticated by the exposure's own secret instead."""
    return await db.get(WorkflowExposure, exposure_id)


async def get_by_form_token(db: AsyncSession, token: str) -> WorkflowExposure | None:
    """A form by its public link alone - a visitor carries no tenant header, and the
    link is the page's credential."""
    result = await db.execute(select(WorkflowExposure).where(WorkflowExposure.form_token == token))
    return result.scalar_one_or_none()


async def get_channel_listener(db: AsyncSession, bot_id: UUID) -> WorkflowExposure | None:
    """The channel exposure that takes a bot's messages, paused or not - at most one."""
    result = await db.execute(
        select(WorkflowExposure).where(
            WorkflowExposure.adapter == "channel", WorkflowExposure.channel_bot_id == bot_id
        )
    )
    return result.scalar_one_or_none()


async def list_active(
    db: AsyncSession, *, organization_id: UUID, adapter: str
) -> list[WorkflowExposure]:
    """An organization's switched-on exposures of one kind - a polled mailbox's listeners."""
    result = await db.execute(
        select(WorkflowExposure).where(
            WorkflowExposure.organization_id == organization_id,
            WorkflowExposure.adapter == adapter,
            WorkflowExposure.is_active.is_(True),
        )
    )
    return list(result.scalars())


async def update(
    db: AsyncSession, *, exposure: WorkflowExposure, update_data: dict[str, Any]
) -> WorkflowExposure:
    for field, value in update_data.items():
        setattr(exposure, field, value)
    await db.flush()
    await db.refresh(exposure)
    return exposure


async def delete(db: AsyncSession, *, exposure: WorkflowExposure) -> None:
    await db.delete(exposure)
    await db.flush()


async def claim_due_schedules(
    db: AsyncSession, *, now: datetime, limit: int
) -> list[WorkflowExposure]:
    """The active schedules due by `now`, locked so a second heartbeat takes none.

    `FOR UPDATE SKIP LOCKED` is the no-double-fire guard: concurrent heartbeats
    each take a disjoint set, and the caller advances `next_fire_at` under the
    same lock before its transaction commits.
    """
    result = await db.execute(
        select(WorkflowExposure)
        .where(
            WorkflowExposure.adapter == ExposureAdapter.SCHEDULE.value,
            WorkflowExposure.is_active.is_(True),
            WorkflowExposure.next_fire_at <= now,
        )
        .order_by(WorkflowExposure.next_fire_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(result.scalars().all())


async def lock_delivery(db: AsyncSession, *, exposure_id: UUID, delivery_id: str) -> None:
    """Serialize every attempt at one delivery id until this transaction ends.

    Taken before the delivery is looked up, so a provider's retry racing its own
    first attempt waits for that attempt to commit and then finds its row,
    rather than both missing it and admitting two runs. The unique constraint
    stays the source of truth; this keeps it from being the thing that answers.
    """
    await db.execute(
        select(
            func.pg_advisory_xact_lock(
                _DELIVERY_LOCK_NAMESPACE, func.hashtext(f"{exposure_id}:{delivery_id}")
            )
        )
    )


async def lock_signed_copy(db: AsyncSession, *, exposure_id: UUID, signed_digest: str) -> None:
    """Serialize every delivery of one signed request, whatever id each names.

    Taken after `lock_delivery`, in that order everywhere, so two copies under
    different ids answer one run between them rather than both admitting one.
    """
    await db.execute(
        select(
            func.pg_advisory_xact_lock(
                _SIGNED_COPY_LOCK_NAMESPACE, func.hashtext(f"{exposure_id}:{signed_digest}")
            )
        )
    )


async def get_signed_copy(
    db: AsyncSession, *, exposure_id: UUID, signed_digest: str, within: timedelta
) -> WorkflowWebhookDelivery | None:
    """The delivery of the same signed request admitted within `within`, by the database's clock."""
    result = await db.execute(
        select(WorkflowWebhookDelivery)
        .where(
            WorkflowWebhookDelivery.exposure_id == exposure_id,
            WorkflowWebhookDelivery.signed_digest == signed_digest,
            WorkflowWebhookDelivery.created_at > func.now() - within,
        )
        .order_by(WorkflowWebhookDelivery.created_at)
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_delivery(
    db: AsyncSession, *, exposure_id: UUID, delivery_id: str
) -> WorkflowWebhookDelivery | None:
    result = await db.execute(
        select(WorkflowWebhookDelivery).where(
            WorkflowWebhookDelivery.exposure_id == exposure_id,
            WorkflowWebhookDelivery.delivery_id == delivery_id,
        )
    )
    return result.scalar_one_or_none()


async def delivery_for_run(
    db: AsyncSession, *, organization_id: UUID, run_id: UUID
) -> WorkflowWebhookDelivery | None:
    return await db.scalar(
        select(WorkflowWebhookDelivery).where(
            WorkflowWebhookDelivery.organization_id == organization_id,
            WorkflowWebhookDelivery.workflow_run_id == run_id,
        )
    )


async def create_delivery(
    db: AsyncSession,
    *,
    organization_id: UUID,
    exposure_id: UUID,
    delivery_id: str,
    workflow_run_id: UUID,
    signed_digest: str | None = None,
    portal_authority: tuple[UUID, UUID] | None = None,
) -> WorkflowWebhookDelivery:
    delivery = WorkflowWebhookDelivery(
        organization_id=organization_id,
        exposure_id=exposure_id,
        delivery_id=delivery_id,
        workflow_run_id=workflow_run_id,
        signed_digest=signed_digest,
    )
    if portal_authority is not None:
        delivery.portal_grant_id, delivery.portal_authorization_generation = portal_authority
    db.add(delivery)
    await db.flush()
    return delivery


async def list_signed_run_as(
    db: AsyncSession, *, user_id: UUID, for_update: bool = False
) -> list[tuple[WorkflowExposure, str, str]]:
    """The webhook and GitHub exposures that run as one person and are fired by
    whoever holds their own signing secret, in every organization, with the
    workflow's and the organization's names. One fed by an event source holds no
    secret of its own."""
    query = (
        select(WorkflowExposure, Workflow.name, Organization.name)
        .join(Workflow, Workflow.id == WorkflowExposure.workflow_id)
        .join(Organization, Organization.id == WorkflowExposure.organization_id)
        .where(
            WorkflowExposure.execution_principal_user_id == user_id,
            WorkflowExposure.adapter.in_(
                [ExposureAdapter.WEBHOOK.value, ExposureAdapter.GITHUB.value]
            ),
            WorkflowExposure.secret_encrypted.is_not(None),
            WorkflowExposure.source_id.is_(None),
        )
        .order_by(WorkflowExposure.created_at.desc())
    )
    if for_update:
        query = query.with_for_update(of=WorkflowExposure).execution_options(populate_existing=True)
    result = await db.execute(query)
    return [(exposure, workflow, organization) for exposure, workflow, organization in result.all()]
