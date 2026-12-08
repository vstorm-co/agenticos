"""The eval suite rule against a real database: a schedule that mostly re-checks nothing new.

What a mock cannot show: which scheduled runs count (inside the window, run,
and knowing whether they followed a change); that the saving is what the
repeated runs actually spent, answers and grading; that a suite waits behind
its agent while that agent is suggested; that a suite's suggestion drops once
it stops running on a schedule; and that it reaches only those who may change
the suite, in its own organization.
"""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext
from app.db.models.agent import Agent
from app.db.models.dataset import Dataset
from app.db.models.eval_run import ArmRole, ArmSource, EvalRun, EvalRunArm, EvalRunCase
from app.db.models.eval_suite import EvalSuite, EvalSuiteResult
from app.db.models.housekeeping import HousekeepingFinding
from app.repositories import dataset_repo, eval_run_repo, eval_suite_repo
from app.schemas.dataset import DatasetCaseCreate, DatasetCreate
from app.schemas.eval_suite import EvalSuiteUpdate
from app.schemas.housekeeping import HousekeepingSettingsUpdate
from app.services.dataset import DatasetService
from app.services.eval_suite import EvalSuiteService
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


class Suites:
    """Scheduled suites of one tenant and the runs their results record."""

    def __init__(self, db: AsyncSession, tenant: Tenant) -> None:
        self.db = db
        self.tenant = tenant

    async def suite(
        self, *, agent: Agent | None = None, scheduled: bool = True, active: bool = True
    ) -> EvalSuite:
        agent = agent or await self.tenant.agent(published=True)
        dataset = await DatasetService(self.db).create(
            self.tenant.owner, DatasetCreate(name=f"refunds-{uuid.uuid4().hex[:6]}")
        )
        await DatasetService(self.db).add_case(
            self.tenant.owner, dataset.id, DatasetCaseCreate(input="Q", reference_answer="A")
        )
        return await eval_suite_repo.create(
            self.db,
            organization_id=self.tenant.org.id,
            suite=EvalSuite(
                agent_id=agent.id,
                dataset_id=dataset.id,
                owner_user_id=self.tenant.owner.user_id,
                name=f"nightly-{uuid.uuid4().hex[:6]}",
                is_active=active,
                schedule_cron="0 6 * * *" if scheduled else None,
                next_fire_at=NOW + timedelta(hours=1) if scheduled else None,
            ),
        )

    async def ran(
        self,
        suite: EvalSuite,
        *,
        days_ago: int,
        after_change: bool | None,
        cost: str | None = None,
        trigger: str = "schedule",
    ) -> None:
        """A settled result of `suite`, with the eval run it started and what its answer cost."""
        organization_id = self.tenant.org.id
        dataset = await self.db.get(Dataset, suite.dataset_id)
        assert dataset is not None
        version = await dataset_repo.get_version(
            self.db, dataset.id, dataset.latest_version, organization_id=organization_id
        )
        assert version is not None
        agent = await self.db.get(Agent, suite.agent_id)
        assert agent is not None and agent.current_version_id is not None
        run = await eval_run_repo.create(
            self.db,
            organization_id=organization_id,
            run=EvalRun(
                agent_id=suite.agent_id,
                dataset_id=dataset.id,
                dataset_version_id=version.id,
                status="completed",
                scoring={},
                scoring_hash="a" * 64,
                estimate_usd=Decimal("1.00"),
            ),
            arms=[
                EvalRunArm(
                    role=ArmRole.CANDIDATE.value,
                    position=0,
                    source=ArmSource.VERSION.value,
                    agent_version_id=agent.current_version_id,
                    version_number=1,
                    model_label="gpt-test",
                    spec_hash="v",
                )
            ],
        )
        if cost is not None:
            [revision] = await dataset_repo.list_cases(
                self.db, version.id, organization_id=organization_id, limit=None
            )
            arm = await self.db.scalar(select(EvalRunArm).where(EvalRunArm.eval_run_id == run.id))
            assert arm is not None
            await eval_run_repo.add_cases(
                self.db,
                organization_id=organization_id,
                cases=[
                    EvalRunCase(
                        eval_run_id=run.id,
                        arm_id=arm.id,
                        case_id=revision.case_id,
                        case_revision_id=revision.id,
                        position=0,
                        cost_usd=Decimal(cost),
                    )
                ],
            )
        self.db.add(
            EvalSuiteResult(
                organization_id=organization_id,
                suite_id=suite.id,
                trigger=trigger,
                agent_version_id=agent.current_version_id,
                version_number=1,
                status="passed",
                due_at=_days_ago(days_ago),
                started_at=_days_ago(days_ago),
                threshold={"max_confirmed_regressions": 0},
                eval_run_id=run.id,
                after_change=after_change,
            )
        )
        await self.db.flush()

    async def runs(self, suite: EvalSuite, changed: int, unchanged: int, cost: str = "0.5") -> None:
        for day in range(changed):
            await self.ran(suite, days_ago=day + 1, after_change=True, cost=cost)
        for day in range(unchanged):
            await self.ran(suite, days_ago=changed + day + 1, after_change=False, cost=cost)


@pytest.fixture
def suites(db: AsyncSession, tenant: Tenant) -> Suites:
    return Suites(db, tenant)


async def _finding(db: AsyncSession, resource_id: uuid.UUID) -> HousekeepingFinding | None:
    return await db.scalar(
        select(HousekeepingFinding).where(
            HousekeepingFinding.resource_id == resource_id,
            HousekeepingFinding.rule == "eval_schedule_unchanged",
            HousekeepingFinding.closed_at.is_(None),
        )
    )


class TestScheduleUnchanged:
    async def test_four_runs_with_three_repeats_are_suggested_and_three_runs_are_not(
        self, db: AsyncSession, tenant: Tenant, suites: Suites
    ) -> None:
        few = await suites.suite()
        await suites.runs(few, changed=0, unchanged=3)
        enough = await suites.suite()
        await suites.runs(enough, changed=1, unchanged=3)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, few.id) is None
        flagged = await _finding(db, enough.id)
        assert flagged is not None
        assert flagged.resource_type == "eval_suite"
        assert flagged.reason_key == "schedule_unchanged"
        assert flagged.params == {
            "runs": 4,
            "changed": 1,
            "unchanged": 3,
            "days": 30,
            "agent_id": str(enough.agent_id),
        }
        assert flagged.estimated_monthly_usd == Decimal("1.5")

    async def test_seventy_four_per_cent_repeats_is_not_enough(
        self, db: AsyncSession, tenant: Tenant, suites: Suites
    ) -> None:
        suite = await suites.suite()
        for day in range(13):
            await suites.ran(suite, days_ago=day + 1, after_change=True)
        for day in range(37):
            await suites.ran(suite, days_ago=(day % 29) + 1, after_change=False)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, suite.id) is None

    async def test_only_recent_scheduled_runs_that_know_about_a_change_count(
        self, db: AsyncSession, tenant: Tenant, suites: Suites
    ) -> None:
        suite = await suites.suite()
        await suites.runs(suite, changed=0, unchanged=3)
        await suites.ran(suite, days_ago=31, after_change=False)
        await suites.ran(suite, days_ago=5, after_change=None)
        await suites.ran(suite, days_ago=6, after_change=False, trigger="publish")

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, suite.id) is None

    async def test_a_paused_or_unscheduled_suite_and_a_disabled_switch_raise_nothing(
        self, db: AsyncSession, tenant: Tenant, suites: Suites
    ) -> None:
        paused = await suites.suite(active=False)
        await suites.runs(paused, changed=0, unchanged=4)
        unscheduled = await suites.suite(scheduled=False)
        await suites.runs(unscheduled, changed=0, unchanged=4)
        scheduled = await suites.suite()
        await suites.runs(scheduled, changed=0, unchanged=4)
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate(
                {"eval_schedule_unchanged": {"enabled": False}}
            ),
        )

        await service.compute(tenant.org.id, now=NOW)

        for suite in (paused, unscheduled, scheduled):
            assert await _finding(db, suite.id) is None

    async def test_a_suite_waits_behind_its_unused_agent(
        self, db: AsyncSession, tenant: Tenant, suites: Suites
    ) -> None:
        idle = await tenant.agent(created_days=200, published=True)
        suite = await suites.suite(agent=idle)
        await suites.runs(suite, changed=0, unchanged=4)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        agent_findings = await db.scalars(
            select(HousekeepingFinding).where(HousekeepingFinding.resource_id == idle.id)
        )
        assert agent_findings.first() is not None
        assert await _finding(db, suite.id) is None

    @pytest.mark.parametrize(
        "change",
        [
            EvalSuiteUpdate.model_validate({"schedule": None, "on_dependency_change": True}),
            EvalSuiteUpdate(is_active=False),
        ],
        ids=["run on change only", "pause"],
    )
    async def test_the_suggestion_drops_once_the_suite_stops_its_schedule(
        self, db: AsyncSession, tenant: Tenant, suites: Suites, change: EvalSuiteUpdate
    ) -> None:
        suite = await suites.suite()
        await suites.runs(suite, changed=0, unchanged=4)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        assert suite.id in {f.resource_id for f in (await service.findings(tenant.owner)).items}

        await EvalSuiteService(db).update(tenant.owner, suite.agent_id, suite.id, change)

        assert suite.id not in {f.resource_id for f in (await service.findings(tenant.owner)).items}


class TestVisibility:
    async def test_a_suite_reaches_only_those_who_may_change_it(
        self, db: AsyncSession, tenant: Tenant, suites: Suites
    ) -> None:
        suite = await suites.suite()
        await suites.runs(suite, changed=0, unchanged=4)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        service = HousekeepingService(db)
        owner = tenant.owner
        by_key = AuthContext(
            user_id=owner.user_id,
            organization_id=owner.organization_id,
            role=owner.role,
            api_key_id=uuid.uuid4(),
        )

        listed = (await service.findings(owner, resource_type="eval_suite")).items
        assert [(f.resource_id, f.resource_name) for f in listed] == [(suite.id, suite.name)]
        assert listed[0].estimated_monthly_usd == Decimal("2.0")
        for caller in (
            await tenant.person("member"),
            await tenant.person("operator"),
            by_key,
        ):
            assert suite.id not in {f.resource_id for f in (await service.findings(caller)).items}

    async def test_another_organizations_suite_is_never_judged(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        theirs = Suites(db, other)
        suite = await theirs.suite()
        await theirs.runs(suite, changed=0, unchanged=4)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, suite.id) is None


class TestUsage:
    async def test_a_suites_usage_counts_its_runs_changes_and_cost_and_names_its_agent(
        self, db: AsyncSession, tenant: Tenant, suites: Suites
    ) -> None:
        suite = await suites.suite()
        await suites.runs(suite, changed=1, unchanged=2, cost="0.25")
        await suites.ran(suite, days_ago=4, after_change=None, cost="0.25", trigger="publish")
        await suites.ran(suite, days_ago=40, after_change=False, cost="9")

        usage = await HousekeepingService(db).usage(tenant.owner, "eval_suite", suite.id)

        assert usage.eval_suite is not None
        assert usage.eval_suite.model_dump() == {
            "runs_30d": 4,
            "scheduled_30d": 3,
            "after_change_30d": 1,
        }
        assert usage.cost_30d_usd == Decimal("1.00")
        assert usage.last_used_at == _days_ago(1)
        assert [(d.resource_type, d.resource_id) for d in usage.dependants] == [
            ("agent", suite.agent_id)
        ]
        assert usage.hidden_dependants == 0

    async def test_a_suite_that_never_ran_costs_nothing(
        self, db: AsyncSession, tenant: Tenant, suites: Suites
    ) -> None:
        suite = await suites.suite()

        usage = await HousekeepingService(db).usage(tenant.owner, "eval_suite", suite.id)

        assert usage.eval_suite is not None
        assert usage.eval_suite.runs_30d == 0
        assert usage.cost_30d_usd == Decimal(0)
