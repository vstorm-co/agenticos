"""The agent rules against a real database: unused agents, drafts and what they cost.

What a mock cannot show: that "no real run" is read from the last-use copy the
daily pass writes from real runs, so a Builder test or an eval never keeps an
agent in use while a delegated run does; that the 60-day boundary is inclusive;
that a system agent and the AI Architect are never flagged; and that the saving
is what evaluating the agent cost in 30 days.
"""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent, AgentKind, AgentStatus, AgentVersion
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.housekeeping import HousekeepingFinding
from app.db.models.organization_assistant import OrganizationAssistant
from app.db.models.resource_grant import Visibility
from app.db.models.workflow import Workflow, WorkflowVersion
from app.repositories import agent_run_repo
from app.schemas.housekeeping import HousekeepingSettingsUpdate
from app.services.housekeeping import HousekeepingService
from app.services.usage import UsageService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago, _open

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _published(tenant: Tenant, *, created_days: int = 200) -> Agent:
    return await tenant.agent(
        status=AgentStatus.PUBLISHED, published=True, created_days=created_days
    )


async def _run(
    db: AsyncSession,
    tenant: Tenant,
    agent: Agent,
    *,
    days_ago: int,
    surface: RunSurface = RunSurface.WEB,
    cost: str = "0",
    is_test: bool = False,
    parent_run_id: uuid.UUID | None = None,
    routine_kind: str = "trigger",
) -> AgentRun:
    run = await agent_run_repo.create_run(
        db,
        organization_id=tenant.org.id,
        agent_id=agent.id,
        agent_version_id=None,
        user_id=tenant.owner.user_id,
        conversation_id=None,
        surface=surface.value,
        model_label="m",
        started_at=_days_ago(days_ago),
        is_test=is_test,
        parent_run_id=parent_run_id,
        routine_kind=routine_kind,
        routine_origin_id=uuid.uuid4() if routine_kind == "watch" else None,
        routine_policy={} if routine_kind == "watch" else None,
    )
    run.cost_usd = Decimal(cost)
    await db.flush()
    return run


async def _finding(db: AsyncSession, agent: Agent) -> HousekeepingFinding | None:
    return await db.scalar(
        select(HousekeepingFinding).where(
            HousekeepingFinding.resource_id == agent.id,
            HousekeepingFinding.rule == "agent_unused",
            HousekeepingFinding.closed_at.is_(None),
        )
    )


class TestUnused:
    async def test_sixty_days_without_a_real_run_is_suggested_for_archiving(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        fresh = await _published(tenant, created_days=59)
        due = await _published(tenant, created_days=60)
        late = await _published(tenant, created_days=61)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, fresh) is None
        flagged = await _finding(db, late)
        assert flagged is not None
        assert flagged.reason_key == "no_real_run"
        assert flagged.params["days"] == 61
        assert flagged.estimated_monthly_usd is None
        assert await _finding(db, due) is not None

    async def test_unused_time_starts_no_earlier_than_the_first_publication(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        recent = await tenant.agent(
            status=AgentStatus.PUBLISHED, published=True, created_days=200, published_days=10
        )
        due = await tenant.agent(
            status=AgentStatus.PUBLISHED, published=True, created_days=200, published_days=61
        )

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, recent) is None
        flagged = await _finding(db, due)
        assert flagged is not None
        assert flagged.params["days"] == 61

    async def test_only_a_real_run_keeps_an_agent_in_use(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        tested = await _published(tenant)
        evaluated = await _published(tenant)
        delegate = await _published(tenant)
        used = await _published(tenant)
        watched = await _published(tenant)
        proactive = await _published(tenant)
        await _run(db, tenant, tested, days_ago=10, is_test=True)
        await _run(
            db, tenant, watched, days_ago=10, surface=RunSurface.PROACTIVE, routine_kind="watch"
        )
        await _run(db, tenant, proactive, days_ago=10, surface=RunSurface.PROACTIVE)
        await _run(db, tenant, evaluated, days_ago=10, surface=RunSurface.EVAL)
        parent = await _run(db, tenant, used, days_ago=10)
        await _run(db, tenant, delegate, days_ago=10, parent_run_id=parent.id)

        await UsageService(db).aggregate(now=NOW)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert {rid for _, rid, rule in await _open(db, tenant.org) if rule == "agent_unused"} == {
            tested.id,
            evaluated.id,
            proactive.id,
        }

    async def test_system_inline_architect_draft_and_archived_agents_are_never_flagged(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        judge = await _published(tenant)
        judge.kind = AgentKind.JUDGE.value
        architect = await _published(tenant)
        db.add(OrganizationAssistant(organization_id=tenant.org.id, agent_id=architect.id))
        inline = await _published(tenant)
        inline.workflow_id = (await tenant.workflow()).id
        inline.workflow_node_id = uuid.uuid4()
        await tenant.agent(created_days=200)
        await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=10, created_days=200)
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert {rule for _, _, rule in await _open(db, tenant.org)} <= {"no_history"}

    async def test_a_switched_off_threshold_flags_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _published(tenant)
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner, HousekeepingSettingsUpdate.model_validate({"agent": {"enabled": False}})
        )

        await service.compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()


class TestSaving:
    async def test_the_saving_is_what_evaluating_it_cost_in_thirty_days(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await _published(tenant)
        await _run(db, tenant, agent, days_ago=5, surface=RunSurface.EVAL, cost="1.25")
        await _run(db, tenant, agent, days_ago=20, surface=RunSurface.EVAL, cost="0.75")
        await _run(db, tenant, agent, days_ago=40, surface=RunSurface.EVAL, cost="9")
        other = await _published(tenant)
        await _run(db, tenant, other, days_ago=5, cost="4", is_test=True)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, agent)
        assert flagged is not None
        assert flagged.estimated_monthly_usd == Decimal("2.000000")
        untouched = await _finding(db, other)
        assert untouched is not None
        assert untouched.estimated_monthly_usd is None

    async def test_routines_of_an_unused_agent_wait_behind_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await _published(tenant)
        routine = await tenant.routine(agent, is_active=True, created_at=NOW - timedelta(days=200))

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert ("agent", agent.id, "agent_unused") in await _open(db, tenant.org)
        assert not {rid for _, rid, _ in await _open(db, tenant.org)} & {routine.id}


async def _calls(tenant: Tenant, workflow: Workflow, agent: Agent) -> None:
    version = WorkflowVersion(
        workflow_id=workflow.id,
        organization_id=tenant.org.id,
        version=1,
        graph={
            "nodes": [
                {
                    "id": "n1",
                    "definition_id": "agent.run",
                    "config": {"agent": {"agent_id": str(agent.id)}},
                }
            ]
        },
    )
    tenant.db.add(version)
    await tenant.db.flush()
    workflow.current_version_id = version.id
    await tenant.db.flush()


class TestDependants:
    async def test_an_agents_usage_names_what_runs_for_it_and_the_workflows_that_call_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await _published(tenant)
        other = await _published(tenant)
        calling = await tenant.workflow()
        elsewhere = await tenant.workflow()
        retired = await tenant.workflow(archived_days=10)
        for workflow, target in ((calling, agent), (elsewhere, other), (retired, agent)):
            await _calls(tenant, workflow, target)

        watch = await tenant.watch(
            tenant.owner, agent_id=agent.id, approved_sources={}, is_active=True
        )

        usage = await HousekeepingService(db).usage(tenant.owner, "agent", agent.id)

        assert [(d.resource_type, d.resource_id) for d in usage.dependants] == [
            ("watch", watch.id),
            ("workflow", calling.id),
        ]

    async def test_an_agents_usage_names_the_agents_that_delegate_to_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await _published(tenant)
        lead = await _published(tenant)
        version = await db.get(AgentVersion, lead.current_version_id)
        assert version is not None
        pin = {"agent_id": str(agent.id), "agent_version_id": str(agent.current_version_id)}
        version.spec = {"name": lead.name, "subagents": [pin]}
        await db.flush()

        usage = await HousekeepingService(db).usage(tenant.owner, "agent", agent.id)

        assert [(d.resource_type, d.resource_id) for d in usage.dependants] == [("agent", lead.id)]

    async def test_an_agents_usage_keeps_eval_spend_apart_from_real_runs(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await _published(tenant)
        await _run(db, tenant, agent, days_ago=3, cost="0.50")
        await _run(db, tenant, agent, days_ago=5, surface=RunSurface.EVAL, cost="1.25")

        usage = await HousekeepingService(db).usage(tenant.owner, "agent", agent.id)

        assert usage.cost_30d_usd == Decimal("0.5")
        assert usage.eval_cost_30d_usd == Decimal("1.25")

    async def test_an_agent_made_after_uses_were_recorded_and_never_run_says_so(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        fresh = await _published(tenant, created_days=20)
        old = await _published(tenant, created_days=2000)

        service = HousekeepingService(db)
        assert (await service.usage(tenant.owner, "agent", fresh.id)).never_used is True
        assert (await service.usage(tenant.owner, "agent", old.id)).never_used is False

    async def test_a_workflow_the_caller_may_not_view_is_counted_never_named(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(owner=member, status=AgentStatus.PUBLISHED, published=True)
        shared = await tenant.workflow()
        private = await tenant.workflow()
        private.visibility = Visibility.PRIVATE.value
        for workflow in (shared, private):
            await _calls(tenant, workflow, agent)

        usage = await HousekeepingService(db).usage(member, "agent", agent.id)

        assert [(d.resource_type, d.resource_id) for d in usage.dependants] == [
            ("workflow", shared.id)
        ]
        assert usage.hidden_dependants == 1
        owner_view = await HousekeepingService(db).usage(tenant.owner, "agent", agent.id)
        assert {d.resource_id for d in owner_view.dependants} == {shared.id, private.id}
        assert owner_view.hidden_dependants == 0
