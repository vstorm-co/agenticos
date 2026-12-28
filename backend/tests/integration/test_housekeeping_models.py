"""The model profile rules against a real database.

What a mock cannot show: which stored references keep a profile from counting as
never used - an archived agent's old version, a workflow step, the organization's
grading model - and that a run carrying its label does too, unless the profile was
renamed; and, for a rarely used agent on a costly model, which runs are counted,
where the top quarter of prices falls, and which model is offered as the cheaper
one: its own provider's first, then a current model of that provider to add on its
key, then another provider's - only ever one the organization can run.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.permissions import AuthContext
from app.db.models.agent import Agent, AgentStatus, AgentVersion
from app.db.models.agent_run import RunSurface
from app.db.models.credential import ModelProfile
from app.db.models.housekeeping import HousekeepingFinding
from app.db.models.workflow import WorkflowVersion
from app.repositories import agent_run_repo
from app.schemas.housekeeping import HousekeepingSettingsUpdate
from app.services.housekeeping import HousekeepingService
from tests.integration._keys import provider_key
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago, _open

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _profile(
    tenant: Tenant,
    *,
    days: int = 200,
    output: str | None = "1",
    input_price: str = "0.5",
    model: str = "local-model",
) -> ModelProfile:
    profile = ModelProfile(
        organization_id=tenant.org.id,
        label=f"Model {uuid.uuid4().hex[:6]}",
        provider="openai",
        model=model,
        base_url="http://models.internal/v1",
        runs_without_key=True,
        custom_pricing=None
        if output is None
        else {"currency": "USD", "input": input_price, "output": output},
        created_at=_days_ago(days),
    )
    tenant.db.add(profile)
    await tenant.db.flush()
    return profile


async def _keyed(tenant: Tenant, *, provider: str, model: str) -> ModelProfile:
    profile = ModelProfile(
        organization_id=tenant.org.id,
        label=f"Model {uuid.uuid4().hex[:6]}",
        provider=provider,
        model=model,
        secret_id=await provider_key(tenant.db, tenant.org.id, purpose=provider),
        created_at=_days_ago(200),
    )
    tenant.db.add(profile)
    await tenant.db.flush()
    return profile


async def _serving(
    tenant: Tenant,
    profile: ModelProfile,
    *,
    published_days: int = 90,
    owner: AuthContext | None = None,
) -> Agent:
    agent = await tenant.agent(
        owner=owner, status=AgentStatus.PUBLISHED, published=True, published_days=published_days
    )
    version = await tenant.db.get(AgentVersion, agent.current_version_id)
    assert version is not None
    version.spec = {"model_profile_id": str(profile.id)}
    await tenant.db.flush()
    return agent


async def _runs(
    tenant: Tenant,
    agent: Agent,
    profile: ModelProfile,
    count: int,
    *,
    days_ago: int = 3,
    label: str | None = None,
    surface: RunSurface = RunSurface.WEB,
    is_test: bool = False,
    cost: str | None = None,
) -> None:
    for _ in range(count):
        run = await agent_run_repo.create_run(
            tenant.db,
            organization_id=tenant.org.id,
            agent_id=agent.id,
            agent_version_id=None,
            user_id=tenant.owner.user_id,
            conversation_id=None,
            surface=surface.value,
            model_label=label or profile.label,
            started_at=_days_ago(days_ago),
            is_test=is_test,
        )
        run.input_tokens = 1000
        run.output_tokens = 1000
        if cost is not None:
            run.cost_usd = Decimal(cost)
    await tenant.db.flush()


async def _finding(
    db: AsyncSession, resource_id: uuid.UUID, rule: str
) -> HousekeepingFinding | None:
    return await db.scalar(
        select(HousekeepingFinding).where(
            HousekeepingFinding.resource_id == resource_id,
            HousekeepingFinding.rule == rule,
            HousekeepingFinding.closed_at.is_(None),
        )
    )


UNUSED = "model_profile_no_history"
COSTLY = "agent_expensive_model"


class TestNeverUsed:
    async def test_a_profile_nothing_used_is_suggested_once_past_the_threshold(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        young = await _profile(tenant, days=29)
        old = await _profile(tenant, days=31)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, young.id, UNUSED) is None
        flagged = await _finding(db, old.id, UNUSED)
        assert flagged is not None
        assert flagged.resource_type == "model_profile"
        assert flagged.reason_key == "model_never_used"
        assert flagged.params == {"since": _days_ago(31).isoformat(), "days": 31}
        assert flagged.estimated_monthly_usd is None

    async def test_an_archived_agents_old_version_still_counts_as_history(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        profile = await _profile(tenant)
        agent = await tenant.agent(status=AgentStatus.ARCHIVED, archived_days=10, published=True)
        db.add(
            AgentVersion(
                agent_id=agent.id,
                organization_id=tenant.org.id,
                version=2,
                spec={"reviewers": [{"model_profile_id": str(profile.id)}]},
            )
        )
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, profile.id, UNUSED) is None

    async def test_a_workflow_step_or_the_grading_model_counts_as_history(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        in_workflow, grading, unused = [await _profile(tenant) for _ in range(3)]
        workflow = await tenant.workflow()
        db.add(
            WorkflowVersion(
                workflow_id=workflow.id,
                organization_id=tenant.org.id,
                version=1,
                graph={"nodes": [{"config": {"model_profile_id": str(in_workflow.id)}}]},
            )
        )
        tenant.org.grading_model_profile_id = grading.id
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, in_workflow.id, UNUSED) is None
        assert await _finding(db, grading.id, UNUSED) is None
        assert await _finding(db, unused.id, UNUSED) is not None

    async def test_a_profile_another_falls_back_to_counts_as_history(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        fallback, lone = await _profile(tenant), await _profile(tenant)
        primary = await _profile(tenant)
        primary.fallback_profile_ids = [str(fallback.id)]
        lone.fallback_profile_ids = [str(lone.id)]
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, fallback.id, UNUSED) is None
        assert await _finding(db, lone.id, UNUSED) is not None

    async def test_a_run_under_its_label_since_it_was_created_counts_as_use(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        ran, earlier = await _profile(tenant, days=100), await _profile(tenant, days=100)
        agent = await tenant.agent()
        await _runs(tenant, agent, ran, 1, days_ago=50)
        await _runs(tenant, agent, earlier, 1, days_ago=150)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, ran.id, UNUSED) is None
        assert await _finding(db, earlier.id, UNUSED) is not None

    async def test_a_renamed_profile_is_never_taken_for_unused(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        renamed, repriced = await _profile(tenant), await _profile(tenant)
        for profile, fields in ((renamed, ["label"]), (repriced, ["custom_pricing"])):
            await record_audit(
                db,
                actor_user_id=tenant.owner.user_id,
                organization_id=tenant.org.id,
                action="model_profile.updated",
                target_type="model_profile",
                target_id=str(profile.id),
                details={"fields": fields},
            )

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, renamed.id, UNUSED) is None
        assert await _finding(db, repriced.id, UNUSED) is not None

    async def test_switched_off_or_another_organizations_profile_raises_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        await _profile(other)
        await _profile(tenant)
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate({"model_profile": {"enabled": False}}),
        )

        await service.compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()

    async def test_only_those_who_manage_connections_see_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        profile = await _profile(tenant)
        member = await tenant.person("member")
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        listed = (await service.findings(tenant.owner, resource_type="model_profile")).items

        assert [(item.resource_id, item.resource_name) for item in listed] == [
            (profile.id, profile.label)
        ]
        assert (await service.findings(member, resource_type="model_profile")).items == []

    async def test_it_stops_being_listed_once_an_agent_names_the_profile(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        profile = await _profile(tenant)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        agent = await tenant.agent()
        agent.draft_spec = {"model_profile_id": str(profile.id)}
        await db.flush()

        assert (await service.findings(tenant.owner, resource_type="model_profile")).items == []


class TestExpensiveModel:
    async def _organization(self, tenant: Tenant) -> tuple[ModelProfile, ModelProfile]:
        """The costly model, and the next one down, which is the one offered."""
        costly = await _profile(tenant, output="15", input_price="3")
        await _profile(tenant, output="1", input_price="0.25")
        step = await _profile(tenant, output="4", input_price="1")
        await _profile(tenant, output="2", input_price="0.5")
        return costly, step

    async def test_a_rarely_used_agent_on_the_costliest_model_is_named_with_the_numbers(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly, step = await self._organization(tenant)
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 12)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, agent.id, COSTLY)
        assert flagged is not None
        assert flagged.resource_type == "agent"
        assert flagged.reason_key == "expensive_model"
        assert flagged.params == {
            "runs": 12,
            "days": 30,
            "profile": costly.label,
            "cheaper_profile": step.label,
            "cheaper_profile_id": str(step.id),
            "same_provider": True,
            "spent_usd": "0.22",
            "cheaper_spent_usd": "0.06",
        }
        assert flagged.estimated_monthly_usd == Decimal("0.16")

    async def test_the_saving_is_the_difference_of_the_totals_as_printed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly, _ = await self._organization(tenant)
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 9)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, agent.id, COSTLY)
        assert flagged is not None
        spent = Decimal(str(flagged.params["spent_usd"]))
        cheaper = Decimal(str(flagged.params["cheaper_spent_usd"]))
        assert (spent, cheaper) == (Decimal("0.16"), Decimal("0.04"))
        assert flagged.estimated_monthly_usd == spent - cheaper

    @pytest.mark.parametrize(
        ("tests", "elsewhere", "rest"),
        [("0.10", None, "test"), (None, "0.10", "models"), ("0.10", "0.10", "both")],
    )
    async def test_spend_the_rule_does_not_count_is_named_when_it_is_noticeable(
        self,
        db: AsyncSession,
        tenant: Tenant,
        tests: str | None,
        elsewhere: str | None,
        rest: str,
    ) -> None:
        costly, step = await self._organization(tenant)
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 9, cost="0.02")
        if tests is not None:
            await _runs(tenant, agent, costly, 1, is_test=True, cost=tests)
        if elsewhere is not None:
            await _runs(tenant, agent, costly, 1, label=step.label, cost=elsewhere)
        await _runs(tenant, agent, costly, 1, surface=RunSurface.EVAL, cost="5")

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, agent.id, COSTLY)
        assert flagged is not None
        recorded = Decimal("0.18") + sum(Decimal(x) for x in (tests, elsewhere) if x is not None)
        assert flagged.params["recorded_usd"] == str(recorded)
        assert flagged.params["rest"] == rest

    async def test_a_small_or_absent_rest_says_nothing_more(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly, _ = await self._organization(tenant)
        agent = await _serving(tenant, costly)
        quiet = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 9, cost="0.02")
        await _runs(tenant, agent, costly, 1, is_test=True, cost="0.01")
        await _runs(tenant, quiet, costly, 9, cost="0.02")
        await _runs(tenant, quiet, costly, 1, surface=RunSurface.EVAL, cost="5")

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        for judged in (agent, quiet):
            flagged = await _finding(db, judged.id, COSTLY)
            assert flagged is not None
            assert "recorded_usd" not in flagged.params
            assert "rest" not in flagged.params

    async def test_an_agent_whose_version_names_another_model_is_not_judged(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly, step = await self._organization(tenant)
        reviewed = await _serving(tenant, costly)
        version = await db.get(AgentVersion, reviewed.current_version_id)
        assert version is not None
        version.spec = {
            "model_profile_id": str(costly.id),
            "reviewers": [{"model_profile_id": str(step.id)}],
        }
        await _runs(tenant, reviewed, costly, 12)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, reviewed.id, COSTLY) is None

    async def test_twenty_counted_runs_is_rare_and_twenty_one_is_not(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly, _ = await self._organization(tenant)
        rare, busy, idle = [await _serving(tenant, costly) for _ in range(3)]
        await _runs(tenant, rare, costly, 20)
        await _runs(tenant, rare, costly, 3, is_test=True)
        await _runs(tenant, rare, costly, 3, surface=RunSurface.EVAL)
        await _runs(tenant, rare, costly, 3, days_ago=31)
        await _runs(tenant, busy, costly, 21)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        rare_finding = await _finding(db, rare.id, COSTLY)
        assert rare_finding is not None
        assert rare_finding.params["runs"] == 20
        assert await _finding(db, busy.id, COSTLY) is None
        assert await _finding(db, idle.id, COSTLY) is None

    async def test_runs_under_another_models_label_are_not_this_models(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly, _ = await self._organization(tenant)
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 5, label="Before the switch")

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, agent.id, COSTLY) is None

    async def test_a_model_outside_the_top_quarter_is_not_costly(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await self._organization(tenant)
        second = (
            await db.scalars(
                select(ModelProfile).where(
                    ModelProfile.organization_id == tenant.org.id,
                    ModelProfile.custom_pricing["output"].astext == "4",
                )
            )
        ).one()
        agent = await _serving(tenant, second)
        await _runs(tenant, agent, second, 3)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, agent.id, COSTLY) is None

    async def test_a_model_no_agent_runs_on_is_offered_too(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly = await _profile(tenant, output="15", input_price="3")
        idle = await _profile(tenant, output="1", input_price="0.25")
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 3)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, agent.id, COSTLY)
        assert flagged is not None
        assert flagged.params["cheaper_profile_id"] == str(idle.id)

    async def test_its_own_providers_model_is_offered_before_a_dearer_one_elsewhere(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly = await _profile(tenant, output="15", input_price="3")
        own = await _profile(tenant, output="1", input_price="0.25")
        await _keyed(tenant, provider="anthropic", model="claude-haiku-4-5")
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 3)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, agent.id, COSTLY)
        assert flagged is not None
        assert flagged.params["cheaper_profile_id"] == str(own.id)
        assert flagged.params["same_provider"] is True

    async def test_another_providers_model_is_offered_when_its_own_has_none_cheaper(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly = await _profile(tenant, output="15", input_price="3")
        await _profile(tenant, output="14", input_price="10")
        elsewhere = await _keyed(tenant, provider="anthropic", model="claude-haiku-4-5")
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 3)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, agent.id, COSTLY)
        assert flagged is not None
        assert flagged.params["cheaper_profile_id"] == str(elsewhere.id)
        assert flagged.params["same_provider"] is False

    async def test_a_current_model_of_its_provider_is_offered_to_add_on_its_key(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly = await _keyed(tenant, provider="anthropic", model="claude-opus-5")
        await _profile(tenant, output="1", input_price="0.25")
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 3)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, agent.id, COSTLY)
        assert flagged is not None
        assert "cheaper_profile_id" not in flagged.params
        assert flagged.params["cheaper_model"] == "claude-sonnet-5"
        assert flagged.params["cheaper_provider"] == "anthropic"
        assert flagged.params["cheaper_profile"] == "Claude Sonnet 5"
        assert flagged.params["same_provider"] is True

    async def test_a_model_a_profile_already_names_is_not_offered_to_add(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly = await _keyed(tenant, provider="anthropic", model="claude-opus-5")
        await _profile(tenant, output="1", input_price="0.25")
        unkeyed = await _keyed(tenant, provider="anthropic", model="claude-sonnet-5")
        unkeyed.secret_id = None
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 3)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        flagged = await _finding(db, agent.id, COSTLY)
        assert flagged is not None
        assert flagged.params["cheaper_model"] == "claude-haiku-4-5"

    async def test_nothing_is_offered_to_add_behind_a_custom_endpoint(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly = await _profile(tenant, output="15", input_price="3", model="gpt-5.6-sol")
        await _profile(tenant, output="14", input_price="10")
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 3)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, agent.id, COSTLY) is None

    async def test_an_unpriced_model_is_never_compared(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly = await _profile(tenant, output="15", input_price="3")
        unpriced = await _profile(tenant, output=None, model=f"unlisted-{uuid.uuid4().hex}")
        await _serving(tenant, unpriced)
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 3)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, agent.id, COSTLY) is None

    async def test_a_model_without_a_key_is_never_offered(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly = await _profile(tenant, output="15", input_price="3")
        keyless = await _profile(tenant, output="1", input_price="0.25")
        keyless.runs_without_key = False
        await _serving(tenant, keyless)
        agent = await _serving(tenant, costly)
        await _runs(tenant, agent, costly, 3)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, agent.id, COSTLY) is None

    async def test_an_agent_published_under_thirty_days_ago_is_not_judged_yet(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly, _ = await self._organization(tenant)
        agent = await _serving(tenant, costly, published_days=29)
        await _runs(tenant, agent, costly, 3)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, agent.id, COSTLY) is None

    async def test_the_pass_never_changes_the_agent_and_can_be_switched_off(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly, _ = await self._organization(tenant)
        agent = await _serving(tenant, costly)
        agent.draft_spec = {"model_profile_id": str(costly.id)}
        await _runs(tenant, agent, costly, 3)
        service = HousekeepingService(db)

        await service.compute(tenant.org.id, now=NOW)
        version = await db.get(AgentVersion, agent.current_version_id)
        await db.refresh(agent)

        assert await _finding(db, agent.id, COSTLY) is not None
        assert agent.draft_spec == {"model_profile_id": str(costly.id)}
        assert version is not None and version.spec == {"model_profile_id": str(costly.id)}

        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate(
                {"agent_expensive_model": {"enabled": False}}
            ),
        )
        await service.compute(tenant.org.id, now=NOW)

        assert await _finding(db, agent.id, COSTLY) is None

    async def test_the_amounts_are_left_out_for_a_reader_who_may_not_see_spending(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        costly, step = await self._organization(tenant)
        member = await tenant.person("member")
        agent = await _serving(tenant, costly, owner=member)
        await _runs(tenant, agent, costly, 3)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)

        owner_view = (await service.findings(tenant.owner, rule=COSTLY)).items[0]
        member_view = (await service.findings(member, rule=COSTLY)).items[0]

        assert owner_view.params["spent_usd"] == "0.05"
        assert owner_view.estimated_monthly_usd == Decimal("0.03")
        assert member_view.params == {
            "runs": 3,
            "days": 30,
            "profile": costly.label,
            "cheaper_profile": step.label,
            "cheaper_profile_id": str(step.id),
            "same_provider": True,
        }
        assert member_view.estimated_monthly_usd is None
