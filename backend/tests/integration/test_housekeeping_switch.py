"""The organization's Housekeeping switch: off, nothing is judged, served, paused or revoked."""

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import AgentStatus
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.background_job import BackgroundJob
from app.schemas.housekeeping import HousekeepingSettingsUpdate, resolve_settings
from app.services.housekeeping import ApiKeyRevocationPolicy, Digest, HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant, _open
from tests.integration.test_housekeeping_access import _key, _policy
from tests.integration.test_housekeeping_auto_pause import _actions, _pass, _switch, _unread
from tests.integration.test_housekeeping_digest import MONDAY

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _housekeeping(tenant: Tenant, *, on: bool) -> None:
    await HousekeepingService(tenant.db).update_settings(
        tenant.owner, HousekeepingSettingsUpdate(enabled=on)
    )


async def _passes_queued(db: AsyncSession) -> list[BackgroundJob]:
    return list(
        await db.scalars(select(BackgroundJob).where(BackgroundJob.kind == "compute-housekeeping"))
    )


def test_housekeeping_is_on_unless_switched_off() -> None:
    assert resolve_settings(None).enabled is True
    assert resolve_settings({"enabled": "no"}).enabled is True
    assert resolve_settings({"enabled": False}).enabled is False


async def test_switched_off_nothing_is_served_and_the_open_suggestions_are_kept(
    db: AsyncSession, tenant: Tenant
) -> None:
    agent = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
    service = HousekeepingService(db)
    await service.compute(tenant.org.id, now=NOW)
    found = await _open(db, tenant.org)
    assert ("agent", agent.id, "archived_long") in found

    await _housekeeping(tenant, on=False)
    agent.archived_at = None
    await db.flush()
    passed = await service.compute(tenant.org.id, now=NOW + timedelta(days=1))
    closed = await service.reconsider(
        tenant.org.id, resource_type="agent", resource_id=agent.id, actor_user_id=None, change=None
    )

    assert (passed.opened, passed.refreshed, passed.closed, closed) == (0, 0, 0, 0)
    assert await _open(db, tenant.org) == found
    listing = await service.findings(tenant.owner)
    assert (listing.items, listing.total, listing.enabled) == ([], 0, False)
    summary = await service.summary(tenant.owner)
    assert (summary.items, summary.enabled) == ([], False)
    assert (await service.weekly(tenant.owner, now=NOW)).weeks == []
    assert await service.actionable(tenant.owner, now=NOW) == []
    assert await service.organization_wide(tenant.org.id) == []
    assert await Digest(db, tenant.org.id, now=MONDAY).send() == 0


async def test_switching_it_back_on_serves_them_again_and_queues_a_pass(
    db: AsyncSession, tenant: Tenant
) -> None:
    agent = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=181)
    service = HousekeepingService(db)
    await service.compute(tenant.org.id, now=NOW)

    await _housekeeping(tenant, on=False)
    assert await _passes_queued(db) == []
    await _housekeeping(tenant, on=True)
    await _housekeeping(tenant, on=True)

    [item] = (await service.findings(tenant.owner)).items
    assert item.resource_id == agent.id
    assert (await service.summary(tenant.owner)).enabled is True
    [job] = await _passes_queued(db)
    assert job.organization_id == tenant.org.id
    entries = list(
        await db.scalars(
            select(AppAdminAuditLog)
            .where(AppAdminAuditLog.action == "housekeeping.settings_updated")
            .order_by(AppAdminAuditLog.created_at)
        )
    )
    master = {"setting": "enabled", "value": "enabled"}
    assert [entry.details for entry in entries] == [
        {
            "fields": ["enabled"],
            "enabled": False,
            "changes": [master | {"before": True, "after": False}],
        },
        {
            "fields": ["enabled"],
            "enabled": True,
            "changes": [master | {"before": False, "after": True}],
        },
    ]


async def test_switching_it_off_calls_off_the_pauses_not_made_yet_and_hides_the_rest(
    db: AsyncSession, tenant: Tenant
) -> None:
    routine = await _unread(tenant)
    await _switch(tenant)
    await _pass(tenant)

    await _housekeeping(tenant, on=False)
    await _pass(tenant, 8)

    [action] = await _actions(db, routine.id)
    assert (action.closed_reason, action.done_at) == ("policy_off", None)
    assert (await HousekeepingService(db).planned_actions(tenant.owner)).items == []
    await db.refresh(routine)
    assert routine.is_active is True


async def test_switched_off_no_key_is_warned_about_or_revoked(
    db: AsyncSession, tenant: Tenant
) -> None:
    await _policy(tenant, days=90)
    key = await _key(tenant, used_days=400)
    await _housekeeping(tenant, on=False)

    policy = ApiKeyRevocationPolicy(db)
    first = await policy.apply(tenant.org.id, now=NOW)
    later = await policy.apply(tenant.org.id, now=NOW + timedelta(days=8))

    assert (first.warned, first.revoked, later.warned, later.revoked) == (0, 0, 0, 0)
    await db.refresh(key)
    assert (key.revoked_at, key.auto_revoke_warned_at) == (None, None)
