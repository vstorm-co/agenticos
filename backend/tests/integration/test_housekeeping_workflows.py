"""The workflow rules against a real database: idle workflows, abandoned drafts, usage.

What a mock cannot show: that a test run never keeps a workflow in use while a
failed run does; that the cost retention keeps counts as a run; that a workflow
whose retention may have removed a free run is never judged on what is left;
that the 60-day boundary is inclusive and starts no earlier than the first
publication; and what the Usage card reads from the served version's graph.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.db.models.agent import AgentStatus
from app.db.models.housekeeping import HousekeepingFinding
from app.db.models.resource_grant import Visibility
from app.db.models.virtual_table import VirtualTable
from app.db.models.workflow import Workflow, WorkflowStatus, WorkflowVersion
from app.db.models.workflow_run import WorkflowRetainedSpend, WorkflowRun
from app.schemas.housekeeping import HousekeepingSettingsUpdate
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago, _open

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _created(tenant: Tenant, *, days: int, **settings: object) -> Workflow:
    workflow = await tenant.workflow(settings=settings or None)
    workflow.created_at = _days_ago(days)
    await tenant.db.flush()
    return workflow


async def _published(
    tenant: Tenant,
    *,
    published_days: int = 200,
    graph: dict[str, object] | None = None,
    **settings: object,
) -> Workflow:
    workflow = await _created(tenant, days=max(published_days, 200), **settings)
    version = WorkflowVersion(
        workflow_id=workflow.id,
        organization_id=tenant.org.id,
        version=1,
        graph=graph or {"nodes": []},
        created_at=_days_ago(published_days),
    )
    tenant.db.add(version)
    await tenant.db.flush()
    workflow.current_version_id = version.id
    workflow.status = WorkflowStatus.PUBLISHED.value
    await tenant.db.flush()
    return workflow


async def _run(
    tenant: Tenant,
    workflow: Workflow,
    *,
    days_ago: int,
    mode: str = "real",
    status: str = "succeeded",
    triggered_by: str = "schedule",
) -> None:
    run_id = uuid.uuid4()
    tenant.db.add(
        WorkflowRun(
            id=run_id,
            organization_id=tenant.org.id,
            workflow_id=workflow.id,
            draft_graph_snapshot={},
            root_run_id=run_id,
            mode=mode,
            status=status,
            triggered_by=triggered_by,
            input={},
            created_at=_days_ago(days_ago),
            started_at=_days_ago(days_ago),
            ended_at=_days_ago(days_ago),
        )
    )
    await tenant.db.flush()


async def _retained(tenant: Tenant, workflow: Workflow, *, days_ago: int) -> None:
    tenant.db.add(
        WorkflowRetainedSpend(
            run_id=uuid.uuid4(),
            organization_id=tenant.org.id,
            workflow_id=workflow.id,
            admitted_at=_days_ago(days_ago),
            cost_usd=Decimal("0.10"),
        )
    )
    await tenant.db.flush()


async def _finding(db: AsyncSession, workflow: Workflow, rule: str) -> HousekeepingFinding | None:
    return await db.scalar(
        select(HousekeepingFinding).where(
            HousekeepingFinding.resource_id == workflow.id,
            HousekeepingFinding.rule == rule,
            HousekeepingFinding.closed_at.is_(None),
        )
    )


async def _settings_changed(
    tenant: Tenant, workflow: Workflow, *fields: str, days_ago: int
) -> None:
    entry = await record_audit(
        tenant.db,
        actor_user_id=tenant.owner.user_id,
        organization_id=tenant.org.id,
        action="workflow.settings_updated",
        target_type="workflow",
        target_id=str(workflow.id),
        details={"fields": sorted(fields)},
    )
    entry.created_at = _days_ago(days_ago)
    await tenant.db.flush()


def _flagged(found: set[tuple[str, uuid.UUID, str]], rule: str) -> set[uuid.UUID]:
    return {resource_id for _, resource_id, key in found if key == rule}


class TestUnused:
    async def test_sixty_days_without_a_run_is_suggested_for_archiving(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        fresh, due, late = [await _published(tenant) for _ in range(3)]
        await _run(tenant, fresh, days_ago=59)
        await _run(tenant, due, days_ago=60)
        await _run(tenant, late, days_ago=61)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, fresh, "workflow_unused") is None
        assert await _finding(db, due, "workflow_unused") is not None
        flagged = await _finding(db, late, "workflow_unused")
        assert flagged is not None
        assert flagged.reason_key == "no_run"
        assert flagged.params == {"since": _days_ago(61).isoformat(), "days": 61}
        assert flagged.estimated_monthly_usd is None

    async def test_idle_time_starts_no_earlier_than_the_first_publication(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        recent = await _published(tenant, published_days=10)
        due = await _published(tenant, published_days=61)
        await _run(tenant, recent, days_ago=150)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, recent, "workflow_unused") is None
        flagged = await _finding(db, due, "workflow_unused")
        assert flagged is not None
        assert flagged.params["days"] == 61

    async def test_a_test_run_is_not_a_use_and_a_failed_or_retained_one_is(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        tested = await _published(tenant)
        failed = await _published(tenant)
        retained = await _published(tenant)
        await _run(tenant, tested, days_ago=5, mode="test", triggered_by="api")
        await _run(tenant, failed, days_ago=5, status="failed")
        await _retained(tenant, retained, days_ago=5)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert _flagged(await _open(db, tenant.org), "workflow_unused") == {tested.id}

    async def test_a_workflow_whose_retention_may_have_removed_a_run_is_left_out(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        short = await _published(tenant, run_retention_days=30)
        long = await _published(tenant, run_retention_days=60)
        succeeded_dropped = await _published(tenant, keep_succeeded_runs=False)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = _flagged(await _open(db, tenant.org), "workflow_unused")
        assert long.id in flagged
        assert not flagged & {short.id, succeeded_dropped.id}

    async def test_idle_time_starts_no_earlier_than_the_last_retention_change(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        lengthened, long_ago, renamed = [await _published(tenant) for _ in range(3)]
        await _settings_changed(tenant, lengthened, "keep_succeeded_runs", days_ago=10)
        await _settings_changed(tenant, long_ago, "run_retention_days", days_ago=70)
        await _settings_changed(tenant, renamed, "timezone", days_ago=10)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert _flagged(await _open(db, tenant.org), "workflow_unused") == {
            long_ago.id,
            renamed.id,
        }
        flagged = await _finding(db, long_ago, "workflow_unused")
        assert flagged is not None and flagged.params["days"] == 70

    async def test_drafts_and_archived_workflows_are_never_suggested_for_archiving(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _created(tenant, days=200)
        await tenant.workflow(archived_days=10)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert _flagged(await _open(db, tenant.org), "workflow_unused") == set()

    async def test_a_switched_off_threshold_flags_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _published(tenant)
        await _created(tenant, days=200)
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate({"workflow": {"enabled": False}}),
        )

        await service.compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()


class TestDraft:
    async def test_a_draft_never_published_nor_run_is_offered_for_deletion(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        fresh = await _created(tenant, days=59)
        old = await _created(tenant, days=61)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, fresh, "workflow_no_history") is None
        flagged = await _finding(db, old, "workflow_no_history")
        assert flagged is not None
        assert flagged.reason_key == "never_published"
        assert flagged.params["days"] == 61

    async def test_a_draft_published_since_the_pass_is_no_longer_offered_for_deletion(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        draft = await _created(tenant, days=61)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        assert draft.id in {f.resource_id for f in (await service.findings(tenant.owner)).items}

        version = WorkflowVersion(
            workflow_id=draft.id, organization_id=tenant.org.id, version=1, graph={"nodes": []}
        )
        db.add(version)
        await db.flush()
        draft.current_version_id = version.id
        draft.status = WorkflowStatus.PUBLISHED.value
        await db.flush()

        assert draft.id not in {f.resource_id for f in (await service.findings(tenant.owner)).items}

    async def test_a_draft_with_any_history_is_kept(self, db: AsyncSession, tenant: Tenant) -> None:
        tested = await _created(tenant, days=200)
        await _run(tenant, tested, days_ago=150, mode="test")
        retained = await _created(tenant, days=200)
        await _retained(tenant, retained, days_ago=150)
        unpublished = await _published(tenant)
        unpublished.status = WorkflowStatus.DRAFT.value
        unpublished.current_version_id = None
        pruned = await _created(tenant, days=200, run_retention_days=30)
        dropped = await _created(tenant, days=200, keep_succeeded_runs=False)
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert not _flagged(await _open(db, tenant.org), "workflow_no_history") & {
            tested.id,
            retained.id,
            unpublished.id,
            pruned.id,
            dropped.id,
        }

    async def test_a_draft_whose_retention_changed_lately_is_kept(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        lately = await _created(tenant, days=200)
        long_ago = await _created(tenant, days=200)
        await _settings_changed(tenant, lately, "run_retention_days", days_ago=10)
        await _settings_changed(tenant, long_ago, "run_retention_days", days_ago=70)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert _flagged(await _open(db, tenant.org), "workflow_no_history") == {long_ago.id}

    async def test_an_archived_draft_waits_for_the_delete_threshold(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        archived = await tenant.workflow(archived_days=179)
        archived.created_at = _days_ago(300)
        due = await tenant.workflow(archived_days=180)
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        found = await _open(db, tenant.org)
        assert _flagged(found, "workflow_no_history") == set()
        assert _flagged(found, "archived_long") == {due.id}


class TestVisibility:
    async def test_a_suggestion_reaches_who_may_edit_the_workflow(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        viewer = await tenant.person("viewer")
        member = await tenant.person("member")
        shared = await _published(tenant)
        private = await _published(tenant)
        private.visibility = Visibility.PRIVATE.value
        await db.flush()
        service = HousekeepingService(db)

        await service.compute(tenant.org.id, now=NOW)

        owner_sees = {f.resource_id for f in (await service.findings(tenant.owner)).items}
        member_sees = {f.resource_id for f in (await service.findings(member)).items}
        assert owner_sees == {shared.id, private.id}
        assert private.id not in member_sees
        assert (await service.findings(viewer)).total == 0

    async def test_another_organizations_workflows_are_never_read(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        foreign = await _published(other)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, foreign, "workflow_unused") is None


def _graph(*nodes: dict[str, object]) -> dict[str, object]:
    return {"nodes": list(nodes)}


class TestUsage:
    async def test_the_card_counts_runs_and_names_the_last_trigger(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        workflow = await _published(tenant)
        await _run(tenant, workflow, days_ago=40, triggered_by="schedule")
        await _run(tenant, workflow, days_ago=3, triggered_by="webhook")
        await _run(tenant, workflow, days_ago=1, mode="test", triggered_by="api")
        await _retained(tenant, workflow, days_ago=10)

        usage = await HousekeepingService(db).usage(tenant.owner, "workflow", workflow.id)

        assert usage.workflow is not None
        assert usage.workflow.runs_30d == 2
        assert usage.workflow.last_trigger == "webhook"
        assert usage.last_used_at == _days_ago(3)

    async def test_a_workflow_never_run_has_no_last_trigger(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        workflow = await _created(tenant, days=5)

        usage = await HousekeepingService(db).usage(tenant.owner, "workflow", workflow.id)

        assert usage.workflow is not None
        assert usage.workflow.runs_30d == 0
        assert usage.workflow.last_trigger is None
        assert usage.dependants == []

    async def test_the_card_names_the_agents_and_tables_the_served_version_uses(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(status=AgentStatus.PUBLISHED, published=True)
        hidden_agent = await tenant.agent(status=AgentStatus.PUBLISHED, published=True)
        hidden_agent.visibility = Visibility.PRIVATE.value
        table = VirtualTable(
            organization_id=tenant.org.id,
            owner_user_id=tenant.owner.user_id,
            name="Invoices",
            visibility=Visibility.ORG.value,
        )
        private_table = VirtualTable(
            organization_id=tenant.org.id, owner_user_id=tenant.owner.user_id, name="Payroll"
        )
        db.add_all([table, private_table])
        await db.flush()
        workflow = await _published(
            tenant,
            graph=_graph(
                {"definition_id": "agent.run", "config": {"agent": {"agent_id": str(agent.id)}}},
                {
                    "definition_id": "agent.run",
                    "config": {"agent": {"agent_id": str(hidden_agent.id)}},
                },
                {
                    "definition_id": "table.record.create",
                    "config": {"table": {"kind": "table", "table_id": str(table.id)}},
                },
                {
                    "definition_id": "table.record.query",
                    "config": {"table": {"kind": "table", "table_id": str(table.id)}},
                },
                {
                    "definition_id": "table.record.get",
                    "config": {"table": {"kind": "table", "table_id": str(private_table.id)}},
                },
            ),
        )
        workflow.owner_user_id = member.user_id
        await db.flush()

        as_member = await HousekeepingService(db).usage(member, "workflow", workflow.id)
        as_owner = await HousekeepingService(db).usage(tenant.owner, "workflow", workflow.id)

        assert [(d.resource_type, d.resource_id) for d in as_member.dependants] == [
            ("agent", agent.id),
            ("table", table.id),
        ]
        assert as_member.hidden_dependants == 2
        assert {d.resource_id for d in as_owner.dependants} == {
            agent.id,
            hidden_agent.id,
            table.id,
            private_table.id,
        }
        assert as_owner.hidden_dependants == 0
