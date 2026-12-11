"""A change made outside the Review menu judges the changed resource's suggestions at once."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.db.models.agent import AgentVersion
from app.repositories import housekeeping as housekeeping_repo
from app.services.agent_registry import AgentRegistryService
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago
from tests.integration.test_housekeeping_knowledge import _base, _bind, _source
from tests.integration.test_housekeeping_models import (
    COSTLY,
    _finding,
    _profile,
    _runs,
    _serving,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _agents_counted(db: AsyncSession, tenant: Tenant) -> int:
    summary = await HousekeepingService(db).summary(tenant.owner)
    return sum(item.count for item in summary.items if item.resource_type == "agent")


async def test_publishing_the_cheaper_model_closes_the_suggestion_at_once(
    db: AsyncSession, tenant: Tenant
) -> None:
    costly = await _profile(tenant, output="15", input_price="3")
    step = await _profile(tenant, output="4", input_price="1")
    await _profile(tenant, output="2", input_price="0.5")
    registry = AgentRegistryService(db)
    agent = await registry.create(
        tenant.owner,
        AgentSpec(name="Contract Reviewer", instructions="Review.", model_profile_id=costly.id),
    )
    first = await registry.publish(tenant.owner, agent.id)
    first.created_at = _days_ago(90)
    await db.flush()
    await _runs(tenant, agent, costly, 12)
    await HousekeepingService(db).compute(tenant.org.id, now=NOW)
    assert await _finding(db, agent.id, COSTLY) is not None
    assert await _agents_counted(db, tenant) == 1

    draft = AgentSpec.model_validate(agent.draft_spec)
    draft.model_profile_id = step.id
    agent.draft_spec = draft.model_dump(mode="json")
    await db.flush()
    second = await registry.publish(tenant.owner, agent.id)

    served = await db.get(AgentVersion, agent.current_version_id)
    assert served is not None and served.id == second.id
    assert await _finding(db, agent.id, COSTLY) is None
    assert await _agents_counted(db, tenant) == 0


async def test_a_suggestion_that_still_holds_is_refreshed_and_others_are_left_alone(
    db: AsyncSession, tenant: Tenant
) -> None:
    costly = await _profile(tenant, output="15", input_price="3")
    await _profile(tenant, output="4", input_price="1")
    await _profile(tenant, output="2", input_price="0.5")
    changed = await _serving(tenant, costly)
    untouched = await _serving(tenant, costly)
    for agent in (changed, untouched):
        await _runs(tenant, agent, costly, 12)
    await HousekeepingService(db).compute(tenant.org.id, now=_days_ago(1))
    await _runs(tenant, changed, costly, 3)

    closed = await HousekeepingService(db).reconsider(
        tenant.org.id,
        resource_type="agent",
        resource_id=changed.id,
        actor_user_id=None,
        change=None,
    )

    assert closed == 0
    refreshed = await _finding(db, changed.id, COSTLY)
    assert refreshed is not None and refreshed.params["runs"] == 15
    left = await _finding(db, untouched.id, COSTLY)
    assert left is not None and left.computed_at == _days_ago(1)


async def test_a_resource_with_no_open_suggestion_is_not_judged(
    db: AsyncSession, tenant: Tenant
) -> None:
    costly = await _profile(tenant, output="15", input_price="3")
    await _profile(tenant, output="2", input_price="0.5")
    agent = await _serving(tenant, costly)
    await _runs(tenant, agent, costly, 12)

    closed = await HousekeepingService(db).reconsider(
        tenant.org.id, resource_type="agent", resource_id=agent.id, actor_user_id=None, change=None
    )

    assert closed == 0
    assert await _finding(db, agent.id, COSTLY) is None


async def test_a_kept_resource_s_suggestion_closes_as_the_nightly_pass_would_close_it(
    db: AsyncSession, tenant: Tenant
) -> None:
    costly = await _profile(tenant, output="15", input_price="3")
    await _profile(tenant, output="2", input_price="0.5")
    agent = await _serving(tenant, costly)
    await _runs(tenant, agent, costly, 12)
    await HousekeepingService(db).compute(tenant.org.id, now=NOW)
    await housekeeping_repo.create_keep(
        db,
        organization_id=tenant.org.id,
        resource_type="agent",
        resource_id=agent.id,
        decided_by_user_id=tenant.owner.user_id,
        reason="other",
        note=None,
        expires_at=None,
    )

    closed = await HousekeepingService(db).reconsider(
        tenant.org.id, resource_type="agent", resource_id=agent.id, actor_user_id=None, change=None
    )

    assert closed == 1
    assert await _finding(db, agent.id, COSTLY) is None


async def test_a_base_waits_behind_an_agent_flagged_since_the_pass(
    db: AsyncSession, tenant: Tenant
) -> None:
    base = await _base(tenant)
    await _source(tenant, base)
    agent = await _bind(tenant, base)
    await HousekeepingService(db).compute(tenant.org.id, now=NOW)
    assert await _finding(db, base.id, "knowledge_unsearched") is not None
    await housekeeping_repo.add_finding(
        db,
        organization_id=tenant.org.id,
        resource_type="agent",
        resource_id=agent.id,
        rule="agent_unused",
        reason_key="no_history",
        params={},
        estimated_monthly_usd=None,
        owner_user_id=None,
        evidence_as_of=NOW,
        now=NOW,
    )

    closed = await HousekeepingService(db).reconsider(
        tenant.org.id,
        resource_type="knowledge_base",
        resource_id=base.id,
        actor_user_id=None,
        change=None,
    )

    assert closed == 1
    assert await _finding(db, base.id, "knowledge_unsearched") is None
