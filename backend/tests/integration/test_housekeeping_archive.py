"""Archiving a resource closes its open suggestions at once, on every archive path."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import AgentStatus
from app.db.models.watch import Watch
from app.services.agent_registry import AgentRegistryService
from app.services.agent_trigger import AgentTriggerService
from app.services.housekeeping import HousekeepingService
from app.services.knowledge_base import KnowledgeBaseService
from app.services.mcp_connection import McpConnectionService
from app.services.skill_versions import SkillVersionService
from app.services.skills import SkillService
from app.services.watches import WatchService
from app.services.workflow_registry import WorkflowRegistryService
from tests.integration.test_housekeeping import NOW, Tenant, _open
from tests.integration.test_housekeeping_agents import _published as _agent
from tests.integration.test_housekeeping_auto_pause import _unread
from tests.integration.test_housekeeping_knowledge import _base, _searched_at, _source
from tests.integration.test_housekeeping_mcp import _server
from tests.integration.test_housekeeping_personal_mcp import _own, _tracking
from tests.integration.test_housekeeping_routines import _paused_since
from tests.integration.test_housekeeping_skills import _fork, _loaded, _skill
from tests.integration.test_housekeeping_workflows import _published as _workflow

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    tenant = await Tenant(db).setup()
    await _tracking(db, days_ago=1000)
    return tenant


async def _flagged(tenant: Tenant, resource_type: str, rule: str) -> set[object]:
    return {
        rid
        for kind, rid, key in await _open(tenant.db, tenant.org)
        if (kind, key) == (resource_type, rule)
    }


async def _gone(tenant: Tenant, resource_type: str, rule: str, rid: object) -> None:
    """Closed, so neither the digest's readers nor the Architect's list name it."""
    service = HousekeepingService(tenant.db)
    assert rid not in await _flagged(tenant, resource_type, rule)
    assert rid not in {f.resource_id for f in await service.actionable(tenant.owner, now=NOW)}
    assert rid not in {f.resource_id for f in await service.organization_wide(tenant.org.id)}
    listed = await service.findings(tenant.owner, resource_type=resource_type, limit=200)
    assert rid not in {f.resource_id for f in listed.items}


async def _pass(tenant: Tenant) -> None:
    await HousekeepingService(tenant.db).compute(tenant.org.id, now=NOW)


async def test_archiving_a_routine_closes_its_suggestion(db: AsyncSession, tenant: Tenant) -> None:
    routine = await _unread(tenant)
    await _pass(tenant)
    assert routine.id in await _flagged(tenant, "routine", "routine_unread")

    await AgentTriggerService(db).archive(tenant.owner, routine.agent_id, routine.id)

    await _gone(tenant, "routine", "routine_unread", routine.id)


async def test_archiving_an_agent_closes_its_own_and_its_routines_suggestions(
    db: AsyncSession, tenant: Tenant
) -> None:
    idle = await _agent(tenant)
    busy = await tenant.agent(
        status=AgentStatus.PUBLISHED, published=True, created_days=200, published_days=10
    )
    routine = await _unread(tenant, busy)
    await _pass(tenant)
    assert idle.id in await _flagged(tenant, "agent", "agent_unused")
    readers = HousekeepingService(db)
    assert idle.id in {f.resource_id for f in await readers.actionable(tenant.owner, now=NOW)}
    listed = await readers.findings(tenant.owner, resource_type="agent")
    assert idle.id in {f.resource_id for f in listed.items}
    assert routine.id in await _flagged(tenant, "routine", "routine_unread")

    registry = AgentRegistryService(db)
    await registry.archive(tenant.owner, idle.id)
    await registry.archive(tenant.owner, busy.id)

    await _gone(tenant, "agent", "agent_unused", idle.id)
    await _gone(tenant, "routine", "routine_unread", routine.id)


async def test_archiving_a_watch_closes_its_suggestion(db: AsyncSession, tenant: Tenant) -> None:
    own = await _own(db, tenant.owner, created_days=1)
    watch = await tenant.watch(tenant.owner, connection_id=own.id)
    await _paused_since(db, Watch, watch.id, 45)
    await _pass(tenant)
    assert watch.id in await _flagged(tenant, "watch", "routine_paused")

    await WatchService(db).archive(tenant.owner, watch.id)

    await _gone(tenant, "watch", "routine_paused", watch.id)


async def test_archiving_a_workflow_closes_its_suggestion(db: AsyncSession, tenant: Tenant) -> None:
    workflow = await _workflow(tenant)
    await _pass(tenant)
    assert workflow.id in await _flagged(tenant, "workflow", "workflow_unused")

    await WorkflowRegistryService(db).archive(tenant.owner, workflow.id)

    await _gone(tenant, "workflow", "workflow_unused", workflow.id)


async def test_archiving_a_knowledge_base_closes_its_suggestion(
    db: AsyncSession, tenant: Tenant
) -> None:
    base = await _base(tenant)
    await _source(tenant, base)
    await _searched_at(tenant, base, NOW.replace(year=NOW.year - 1))
    await _pass(tenant)
    assert base.id in await _flagged(tenant, "knowledge_base", "knowledge_unsearched")

    await KnowledgeBaseService(db).archive(base.id, ctx=tenant.owner)

    await _gone(tenant, "knowledge_base", "knowledge_unsearched", base.id)


async def test_archiving_a_skill_closes_its_suggestion(db: AsyncSession, tenant: Tenant) -> None:
    skill = await _skill(db, tenant)
    await _pass(tenant)
    assert skill.id in await _flagged(tenant, "skill", "skill_unused")

    await SkillService(db).archive(tenant.owner, skill.id)

    await _gone(tenant, "skill", "skill_unused", skill.id)


async def test_archiving_a_skill_closes_its_forks_suggestions(
    db: AsyncSession, tenant: Tenant
) -> None:
    skill = await _skill(db, tenant)
    await _loaded(db, tenant, skill, days_ago=1)
    fork = await _fork(db, tenant, skill)
    await _pass(tenant)
    assert fork.id in await _flagged(tenant, "skill_fork", "fork_unused")

    await SkillService(db).archive(tenant.owner, skill.id)

    await _gone(tenant, "skill_fork", "fork_unused", fork.id)


async def test_archiving_a_fork_closes_its_suggestion(db: AsyncSession, tenant: Tenant) -> None:
    skill = await _skill(db, tenant)
    await _loaded(db, tenant, skill, days_ago=1)
    fork = await _fork(db, tenant, skill)
    await _pass(tenant)
    assert fork.id in await _flagged(tenant, "skill_fork", "fork_unused")

    await SkillVersionService(db).archive_fork(tenant.owner, skill.id, fork.id)

    await _gone(tenant, "skill_fork", "fork_unused", fork.id)


async def test_archiving_an_organization_connection_closes_its_suggestion(
    db: AsyncSession, tenant: Tenant
) -> None:
    server = await _server(db, tenant)
    await _pass(tenant)
    assert server.id in await _flagged(tenant, "mcp_connection", "mcp_unused")

    await McpConnectionService(db).archive_for_org(tenant.owner, connection_id=server.id)

    await _gone(tenant, "mcp_connection", "mcp_unused", server.id)


async def test_archiving_an_own_connection_closes_its_suggestion_where_it_was_judged(
    db: AsyncSession, tenant: Tenant
) -> None:
    own = await _own(db, tenant.owner)
    await _pass(tenant)
    assert own.id in await _flagged(tenant, "mcp_connection", "mcp_personal_unused")

    assert tenant.owner.user_id is not None
    await McpConnectionService(db).archive(user_id=tenant.owner.user_id, connection_id=own.id)

    await _gone(tenant, "mcp_connection", "mcp_personal_unused", own.id)
