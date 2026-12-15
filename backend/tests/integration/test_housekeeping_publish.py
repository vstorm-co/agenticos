"""A publish that stops binding an archived skill offers it for deletion at once.

A skill archived long ago is not offered while a live agent binds it. The publish
that drops the binding hands what the replaced version bound to
`HousekeepingService.freed`, so the suggestion does not wait for the nightly pass.
"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.db.models.agent_environment import AgentEnvironment
from app.services.agent_registry import AgentRegistryService
from tests.integration.test_housekeeping import Tenant
from tests.integration.test_housekeeping_skills import _finding, _served, _skill, _spec

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def test_publishing_without_an_archived_skill_offers_it_for_deletion(
    db: AsyncSession, tenant: Tenant
) -> None:
    dropped = await _skill(db, tenant, archived_days=200)
    kept = await _skill(db, tenant, archived_days=200)
    agent = await tenant.agent(created_days=0)
    await _served(db, tenant, agent, dropped)
    environment = await db.scalar(
        select(AgentEnvironment).where(AgentEnvironment.agent_id == agent.id)
    )
    assert environment is not None
    environment.tracks_latest = True
    await db.flush()
    assert await _finding(db, dropped.id, "archived_long") is None

    spec = AgentSpec.model_validate(_spec(kept))
    await AgentRegistryService(db)._freeze(tenant.owner, agent, spec, note=None, draft=spec)

    assert await _finding(db, dropped.id, "archived_long") is not None
    assert await _finding(db, kept.id, "archived_long") is None


async def test_a_publish_no_environment_follows_frees_nothing(
    db: AsyncSession, tenant: Tenant
) -> None:
    dropped = await _skill(db, tenant, archived_days=200)
    agent = await tenant.agent(created_days=0)
    await _served(db, tenant, agent, dropped)

    spec = AgentSpec.model_validate(_spec())
    await AgentRegistryService(db)._freeze(tenant.owner, agent, spec, note=None, draft=spec)

    assert await _finding(db, dropped.id, "archived_long") is None
