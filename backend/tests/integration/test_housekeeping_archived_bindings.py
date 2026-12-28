"""An agent still bound to an archived skill, knowledge base or MCP server is offered for review."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.db.models.agent import Agent
from app.db.models.housekeeping import HousekeepingFinding
from app.schemas.housekeeping import HousekeepingSettingsUpdate
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant
from tests.integration.test_housekeeping_knowledge import _base
from tests.integration.test_housekeeping_mcp import _served as _served_mcp
from tests.integration.test_housekeeping_mcp import _server
from tests.integration.test_housekeeping_skills import _skill

pytestmark = pytest.mark.anyio

RULE = "agent_archived_bindings"


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _finding(db: AsyncSession, agent: Agent) -> HousekeepingFinding | None:
    return await db.scalar(
        select(HousekeepingFinding).where(
            HousekeepingFinding.resource_id == agent.id,
            HousekeepingFinding.rule == RULE,
            HousekeepingFinding.closed_at.is_(None),
        )
    )


async def _drafting(db: AsyncSession, agent: Agent, **bound: list[str]) -> None:
    agent.draft_spec = AgentSpec(name="Support").model_dump(mode="json") | bound
    await db.flush()


async def test_each_archived_binding_is_named_on_the_agent_that_holds_it(
    db: AsyncSession, tenant: Tenant
) -> None:
    skill = await _skill(db, tenant, archived_days=3)
    base = await _base(tenant, archived_days=3)
    live_skill = await _skill(db, tenant)
    agent = await tenant.agent()
    await _drafting(
        db,
        agent,
        skill_ids=[str(skill.id), str(live_skill.id)],
        collection_ids=[str(base.id)],
    )
    server = await _server(db, tenant, archived_days=3, label="Jira Cloud")
    served = await tenant.agent()
    await _served_mcp(db, tenant, served, server)
    untouched = await tenant.agent()
    await _drafting(db, untouched, skill_ids=[str(live_skill.id)])

    await HousekeepingService(db).compute(tenant.org.id, now=NOW)

    finding = await _finding(db, agent)
    assert finding is not None
    assert finding.reason_key == "archived_bindings"
    assert finding.params == {
        "count": 2,
        "bindings": [
            {"type": "skill", "id": str(skill.id), "name": skill.name},
            {"type": "knowledge_base", "id": str(base.id), "name": base.name},
        ],
    }
    by_server = await _finding(db, served)
    assert by_server is not None
    assert by_server.params["bindings"] == [
        {"type": "mcp_connection", "id": str(server.id), "name": "Jira Cloud"}
    ]
    assert await _finding(db, untouched) is None


async def test_an_archived_agent_and_one_with_the_binding_removed_are_not_offered(
    db: AsyncSession, tenant: Tenant
) -> None:
    skill = await _skill(db, tenant, archived_days=3)
    archived = await tenant.agent(archived_days=1)
    archived.status = "archived"
    await _drafting(db, archived, skill_ids=[str(skill.id)])
    agent = await tenant.agent()
    await _drafting(db, agent, skill_ids=[str(skill.id)])
    service = HousekeepingService(db)
    await service.compute(tenant.org.id, now=NOW)
    assert await _finding(db, archived) is None
    assert await _finding(db, agent) is not None

    await _drafting(db, agent)
    await service.compute(tenant.org.id, now=NOW)

    assert await _finding(db, agent) is None


async def test_nothing_is_offered_while_the_agent_suggestions_are_off(
    db: AsyncSession, tenant: Tenant
) -> None:
    skill = await _skill(db, tenant, archived_days=3)
    agent = await tenant.agent()
    await _drafting(db, agent, skill_ids=[str(skill.id)])
    service = HousekeepingService(db)
    await service.update_settings(
        tenant.owner, HousekeepingSettingsUpdate.model_validate({"agent": {"enabled": False}})
    )

    await service.compute(tenant.org.id, now=NOW)

    assert await _finding(db, agent) is None
