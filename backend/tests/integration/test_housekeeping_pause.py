"""Pausing a routine or a watch from its row closes its firing suggestions at once."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.agent_trigger import TriggerUpdate
from app.schemas.watch import WatchUpdate
from app.services.agent_trigger import AgentTriggerService
from app.services.watches import WatchService
from tests.integration.test_housekeeping import Tenant, _days_ago
from tests.integration.test_housekeeping_archive import _flagged, _gone, _pass
from tests.integration.test_housekeeping_auto_pause import _unread
from tests.integration.test_housekeeping_personal_mcp import _own, _tracking

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    tenant = await Tenant(db).setup()
    await _tracking(db, days_ago=1000)
    return tenant


async def test_pausing_a_routine_closes_its_unread_suggestion(
    db: AsyncSession, tenant: Tenant
) -> None:
    routine = await _unread(tenant)
    await _pass(tenant)
    assert routine.id in await _flagged(tenant, "routine", "routine_unread")

    await AgentTriggerService(db).update(
        tenant.owner, routine.agent_id, routine.id, TriggerUpdate(is_active=False)
    )

    await _gone(tenant, "routine", "routine_unread", routine.id)


async def test_pausing_a_watch_closes_its_unread_suggestion(
    db: AsyncSession, tenant: Tenant
) -> None:
    own = await _own(db, tenant.owner, created_days=1)
    watch = await tenant.watch(
        tenant.owner, connection_id=own.id, is_active=True, created_at=_days_ago(90)
    )
    await _pass(tenant)
    assert watch.id in await _flagged(tenant, "watch", "routine_unread")

    await WatchService(db).update(tenant.owner, watch.id, WatchUpdate(is_active=False))

    await _gone(tenant, "watch", "routine_unread", watch.id)
