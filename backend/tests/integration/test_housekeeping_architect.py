"""What the Architect's housekeeping tools read from a real database, as the run's person.

What a mock cannot show: that a routine's suggestion carries the agent its
routes are addressed under and a fork's the skill, and that the approval card
of an archive or a Keep names only a resource the person may act on in their
own organization - anything else leaves the card to the call's arguments.
"""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.deps import AgentDeps
from app.agents.platform_describers import platform_describer
from app.core.permissions import AuthContext
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago
from tests.integration.test_housekeeping_skills import _fork, _loaded, _skill

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


@contextmanager
def _reading(db: AsyncSession) -> Iterator[None]:
    """The describer's own session, as the test's, which sees what the test wrote."""

    @asynccontextmanager
    async def context() -> AsyncIterator[AsyncSession]:
        yield db

    with patch("app.agents.platform_describers.get_db_context", context):
        yield


async def _describe(ctx: AuthContext, tool: str, args: dict[str, object]) -> dict[str, str] | None:
    describe = platform_describer(f"agenticos_{tool}")
    assert describe is not None
    return await describe(
        AgentDeps(organization_id=ctx.organization_id, run_person=ctx.user_id), args
    )


async def test_a_routine_suggestion_names_its_agent_and_a_fork_suggestion_its_skill(
    db: AsyncSession, tenant: Tenant
) -> None:
    agent = await tenant.agent(published=True)
    routine = await tenant.routine(agent, is_active=True, created_at=_days_ago(200))
    skill = await _skill(db, tenant)
    await _loaded(db, tenant, skill, days_ago=1)
    fork = await _fork(db, tenant, skill, created_days=31)

    await HousekeepingService(db).compute(tenant.org.id, now=NOW)

    parents = {
        item.resource_id: item.parent_id
        for item in (await HousekeepingService(db).findings(tenant.owner)).items
    }
    assert parents[routine.id] == agent.id
    assert parents[fork.id] == skill.id


async def test_an_archive_and_a_keep_card_name_the_routine_and_its_agent(
    db: AsyncSession, tenant: Tenant
) -> None:
    agent = await tenant.agent(published=True)
    routine = await tenant.routine(agent, name="Weekly report")
    keep: dict[str, object] = {
        "resource_type": "routine",
        "resource_id": str(routine.id),
        "duration": "3m",
    }

    with _reading(db):
        archive = await _describe(
            tenant.owner,
            "archive_routine",
            {"agent_id": str(agent.id), "routine_id": str(routine.id)},
        )
        kept = await _describe(tenant.owner, "keep_resource", keep)

    assert archive == {"routine": "Weekly report", "named": "yes", "agent": agent.name}
    assert kept == {"name": "Weekly report", "duration": "3m"}


@pytest.mark.security
async def test_another_organization_s_resource_leaves_the_card_to_its_arguments(
    db: AsyncSession, tenant: Tenant
) -> None:
    other = await Tenant(db).setup()
    agent = await other.agent(published=True)
    routine = await other.routine(agent)
    workflow = await other.workflow()

    with _reading(db):
        described = [
            await _describe(
                tenant.owner,
                "archive_routine",
                {"agent_id": str(agent.id), "routine_id": str(routine.id)},
            ),
            await _describe(tenant.owner, "archive_agent", {"agent_id": str(agent.id)}),
            await _describe(tenant.owner, "archive_workflow", {"workflow_id": str(workflow.id)}),
            await _describe(
                tenant.owner,
                "keep_resource",
                {"resource_type": "routine", "resource_id": str(routine.id), "duration": "6m"},
            ),
        ]

    assert described == [None, None, None, None]


@pytest.mark.security
async def test_a_member_who_may_not_act_on_a_routine_gets_no_name_for_its_keep(
    db: AsyncSession, tenant: Tenant
) -> None:
    viewer = await tenant.person("viewer")
    agent = await tenant.agent(published=True)
    routine = await tenant.routine(agent)
    keep: dict[str, object] = {
        "resource_type": "routine",
        "resource_id": str(routine.id),
        "duration": "never",
    }

    with _reading(db):
        assert await _describe(viewer, "keep_resource", keep) is None
        assert await _describe(tenant.owner, "keep_resource", keep) is not None
