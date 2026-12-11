"""The Housekeeping detail panel's read of one resource: who reaches it and what it holds."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.channel_session import ChannelSession
from app.db.models.conversation import Conversation, Message
from app.db.models.eval_run import EvalRunCase, EvalRunCaseJudgeRun
from app.db.models.eval_suite import EvalSuiteResult
from app.db.models.housekeeping import READ_DAYS_STARTED, HousekeepingReadDay
from app.db.models.resource_grant import ResourceGrant
from app.db.models.resource_last_use import UsageAggregation
from app.db.models.skill_usage import RunSkillUse
from app.repositories import agent_run_repo, housekeeping_repo
from app.schemas.housekeeping import HousekeepingItemRead, HousekeepingSettingsUpdate
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import Tenant
from tests.integration.test_housekeeping_access import _key
from tests.integration.test_housekeeping_channels import _bot
from tests.integration.test_housekeeping_evals import Suites
from tests.integration.test_housekeeping_history import _audit, _suggest
from tests.integration.test_housekeeping_knowledge import _base
from tests.integration.test_housekeeping_mcp import _server
from tests.integration.test_housekeeping_models import _profile
from tests.integration.test_housekeeping_skills import _fork, _skill

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 11, 18, 12, tzinfo=UTC)
"""A Wednesday: the current week started on Monday 16 November."""


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _run(
    tenant: Tenant,
    agent: Agent,
    at: datetime,
    *,
    cost: str = "1",
    model_label: str = "m",
) -> AgentRun:
    run = await agent_run_repo.create_run(
        tenant.db,
        organization_id=tenant.org.id,
        agent_id=agent.id,
        agent_version_id=None,
        user_id=tenant.owner.user_id,
        conversation_id=None,
        surface="web",
        model_label=model_label,
        started_at=at,
    )
    run.cost_usd = Decimal(cost)
    await tenant.db.flush()
    return run


async def _item(
    tenant: Tenant, caller: AuthContext, resource_type: str, resource_id: uuid.UUID
) -> HousekeepingItemRead:
    return await HousekeepingService(tenant.db).item(caller, resource_type, resource_id, now=NOW)


async def _old_agent(tenant: Tenant) -> Agent:
    agent = await tenant.agent()
    agent.created_at = NOW - timedelta(days=400)
    await tenant.db.flush()
    return agent


class TestWhoReachesIt:
    async def test_another_organizations_resource_is_not_found(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        agent = await other.agent()

        with pytest.raises(NotFoundError):
            await _item(tenant, tenant.owner, "agent", agent.id)

    async def test_a_resource_the_caller_may_not_act_on_is_not_found(self, tenant: Tenant) -> None:
        member = await tenant.person("member")
        key = await _key(tenant)

        with pytest.raises(NotFoundError):
            await _item(tenant, member, "api_key", key.id)

    async def test_a_member_reads_their_own_watch(self, tenant: Tenant) -> None:
        member = await tenant.person("member")
        watch = await tenant.watch(member)

        item = await _item(tenant, member, "watch", watch.id)

        assert item.resource_id == watch.id

    async def test_a_member_sees_when_an_admin_changed_their_routine_but_not_who(
        self, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(owner=member)
        routine = await tenant.routine(agent, creator=member)
        await _audit(
            tenant,
            "trigger.updated",
            actor=tenant.owner,
            target_type="agent",
            target_id=agent.id,
            details={"trigger_id": str(routine.id)},
        )

        mine = await _item(tenant, member, "routine", routine.id)
        managed = await _item(tenant, tenant.owner, "routine", routine.id)

        seen = next(event for event in mine.timeline if event.kind == "last_changed")
        full = next(event for event in managed.timeline if event.kind == "last_changed")
        assert seen.at == full.at
        assert seen.actor_user_id is None
        assert full.actor_user_id == tenant.owner.user_id

    async def test_a_member_sees_who_changed_their_routine_when_it_was_them(
        self, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(owner=member)
        routine = await tenant.routine(agent, creator=member)
        await _audit(
            tenant,
            "trigger.updated",
            actor=member,
            target_type="agent",
            target_id=agent.id,
            details={"trigger_id": str(routine.id)},
        )

        item = await _item(tenant, member, "routine", routine.id)

        changed = next(event for event in item.timeline if event.kind == "last_changed")
        assert changed.actor_user_id == member.user_id

    async def test_a_viewer_with_an_edit_grant_reads_the_agent(self, tenant: Tenant) -> None:
        viewer = await tenant.person("viewer")
        agent = await tenant.agent()
        assert viewer.user_id is not None
        tenant.db.add(
            ResourceGrant(
                organization_id=tenant.org.id,
                subject_user_id=viewer.user_id,
                resource_type="agent",
                resource_id=agent.id,
                level="edit",
            )
        )
        await tenant.db.flush()

        item = await _item(tenant, viewer, "agent", agent.id)

        assert item.resource_id == agent.id

    async def test_another_owners_personal_suggestion_stays_with_them(self, tenant: Tenant) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(archived_days=200)
        await housekeeping_repo.add_finding(
            tenant.db,
            organization_id=tenant.org.id,
            resource_type="agent",
            resource_id=agent.id,
            rule="archived_long",
            reason_key="archived_long",
            params={"days": 200},
            estimated_monthly_usd=None,
            owner_user_id=member.user_id,
            evidence_as_of=NOW,
            now=NOW,
        )

        item = await _item(tenant, tenant.owner, "agent", agent.id)

        assert item.suggestions == []

    async def test_a_resource_that_does_not_exist_is_not_found(self, tenant: Tenant) -> None:
        with pytest.raises(NotFoundError):
            await _item(tenant, tenant.owner, "agent", uuid.uuid4())


class TestAgent:
    async def test_it_carries_its_suggestion_weeks_flagged_runs_and_spend(
        self, tenant: Tenant
    ) -> None:
        agent = await _old_agent(tenant)
        await _suggest(
            tenant,
            "agent",
            agent.id,
            rule="agent_expensive_model",
            params={"profile": "big", "runs": 3, "days": 30},
        )
        await _run(tenant, agent, NOW - timedelta(days=1), cost="2", model_label="big")
        await _run(tenant, agent, NOW - timedelta(days=1), cost="1", model_label="small")
        await _run(tenant, agent, NOW - timedelta(days=8), cost="4", model_label="big")

        item = await _item(tenant, tenant.owner, "agent", agent.id)

        assert [suggestion.rule for suggestion in item.suggestions] == ["agent_expensive_model"]
        assert item.activity is not None
        assert (item.activity.primary, item.activity.gap_reason) == ("runs", None)
        assert len(item.activity.weeks) == 13
        current, last = item.activity.weeks[-1], item.activity.weeks[-2]
        assert (current.primary, current.flagged, current.cost_usd) == (2, 1, Decimal(3))
        assert (last.primary, last.flagged, last.cost_usd) == (1, 1, Decimal(4))
        assert item.monthly_cost_usd == Decimal(7)
        assert item.monthly_costs is not None
        assert [month.month.isoformat() for month in item.monthly_costs] == [
            "2026-08-01",
            "2026-09-01",
            "2026-10-01",
            "2026-11-01",
        ]
        assert item.monthly_costs[-1].partial
        assert item.monthly_costs[-1].cost_usd == Decimal(7)

    async def test_a_new_agent_starts_its_chart_the_week_it_was_created(
        self, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        agent.created_at = NOW - timedelta(days=10)
        await tenant.db.flush()

        item = await _item(tenant, tenant.owner, "agent", agent.id)

        assert item.activity is not None
        assert item.activity.gap_reason == "created"
        assert item.activity.series_start.isoformat() == "2026-11-02"
        kept = [week.kept for week in item.activity.weeks]
        assert kept == [False] * 10 + [True] * 3
        assert item.activity.weeks[0].primary is None

    async def test_retention_leaves_the_weeks_and_months_before_it_not_kept(
        self, tenant: Tenant
    ) -> None:
        agent = await _old_agent(tenant)
        tenant.org.retention_days = {"runs": 30}
        await tenant.db.flush()

        item = await _item(tenant, tenant.owner, "agent", agent.id)

        assert item.activity is not None
        assert item.activity.gap_reason == "retention"
        assert item.activity.series_start.isoformat() == "2026-10-26"
        assert item.monthly_costs is not None
        assert [month.kept for month in item.monthly_costs] == [False, False, False, True]
        assert item.monthly_costs[0].cost_usd is None

    async def test_a_new_model_is_marked_on_the_chart(self, tenant: Tenant) -> None:
        agent = await _old_agent(tenant)
        profile = await _profile(tenant)
        for number, spec, days in (
            (1, {}, 200),
            (2, {"model_profile_id": "a model nobody named by id"}, 40),
            (3, {"model_profile_id": str(profile.id)}, 20),
        ):
            tenant.db.add(
                AgentVersion(
                    agent_id=agent.id,
                    organization_id=tenant.org.id,
                    version=number,
                    spec=spec,
                    created_at=NOW - timedelta(days=days),
                )
            )
        await tenant.db.flush()

        item = await _item(tenant, tenant.owner, "agent", agent.id)

        assert item.activity is not None
        [marker] = item.activity.markers
        assert (marker.kind, marker.model_label) == ("model_change", profile.label)
        assert marker.at == NOW - timedelta(days=20)
        published = [event for event in item.timeline if event.kind == "first_published"]
        assert [event.at for event in published] == [NOW - timedelta(days=200)]

    async def test_a_model_named_by_no_profile_is_marked_without_a_label(
        self, tenant: Tenant
    ) -> None:
        agent = await _old_agent(tenant)
        for number, spec, days in ((1, {}, 200), (2, {"model_profile_id": "not-an-id"}, 20)):
            tenant.db.add(
                AgentVersion(
                    agent_id=agent.id,
                    organization_id=tenant.org.id,
                    version=number,
                    spec=spec,
                    created_at=NOW - timedelta(days=days),
                )
            )
        await tenant.db.flush()

        item = await _item(tenant, tenant.owner, "agent", agent.id)

        assert item.activity is not None
        assert [(marker.kind, marker.model_label) for marker in item.activity.markers] == [
            ("model_change", None)
        ]

    async def test_a_caller_who_may_not_see_spending_reads_no_amounts(self, tenant: Tenant) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(owner=member)
        agent.created_at = NOW - timedelta(days=400)
        await _run(tenant, agent, NOW - timedelta(days=1), cost="2")

        item = await _item(tenant, member, "agent", agent.id)

        assert item.activity is not None
        assert item.activity.weeks[-1].primary == 1
        assert item.activity.weeks[-1].cost_usd is None
        assert (item.monthly_cost_usd, item.monthly_costs) == (None, None)


class TestSuggestions:
    async def test_a_resource_the_caller_hid_still_shows_its_suggestions(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(archived_days=200)
        await _suggest(tenant, "agent", agent.id)
        await HousekeepingService(db).mute(tenant.owner, "agent", agent.id)

        item = await _item(tenant, tenant.owner, "agent", agent.id)

        assert item.muted
        assert [suggestion.rule for suggestion in item.suggestions] == ["archived_long"]
        assert [event.kind for event in item.timeline if event.kind == "suggestion_raised"] == [
            "suggestion_raised"
        ]

    async def test_switched_off_it_still_reads_the_resource_but_suggests_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(archived_days=200)
        await _suggest(tenant, "agent", agent.id)
        await HousekeepingService(db).update_settings(
            tenant.owner, HousekeepingSettingsUpdate(enabled=False)
        )

        item = await _item(tenant, tenant.owner, "agent", agent.id)

        assert item.suggestions == []
        assert item.name == agent.name
        assert item.activity is not None


class TestTimelineOnly:
    async def test_an_api_key_has_a_timeline_and_no_chart(self, tenant: Tenant) -> None:
        key = await _key(
            tenant, created_days=400, used_days=50, expires_at=NOW + timedelta(days=30)
        )
        await _audit(
            tenant, "api_key.updated", actor=tenant.owner, target_type="api_key", target_id=key.id
        )

        item = await _item(tenant, tenant.owner, "api_key", key.id)

        assert (item.activity, item.monthly_cost_usd, item.monthly_costs) == (None, None, None)
        assert item.usage is None
        kinds = [event.kind for event in item.timeline]
        assert kinds[:2] == ["created", "last_used"]
        assert set(kinds) == {"created", "last_used", "last_changed", "expires"}
        changed = next(event for event in item.timeline if event.kind == "last_changed")
        assert changed.actor_user_id == tenant.owner.user_id

    async def test_a_fork_was_last_used_when_a_run_last_loaded_its_own_version(
        self, tenant: Tenant
    ) -> None:
        db = tenant.db
        skill = await _skill(db, tenant)
        fork = await _fork(db, tenant, skill, created_days=400)
        agent = await _old_agent(tenant)

        async def loaded(version_id: uuid.UUID | None, at: datetime) -> None:
            run = await _run(tenant, agent, at)
            db.add(
                RunSkillUse(
                    organization_id=tenant.org.id,
                    run_id=run.id,
                    agent_id=agent.id,
                    skill_id=skill.id,
                    skill_version_id=version_id,
                    loaded=True,
                    created_at=at,
                )
            )
            await db.flush()

        await loaded(fork.latest_version_id, NOW - timedelta(days=40))
        await loaded(skill.latest_version_id, NOW - timedelta(days=3))

        item = await _item(tenant, tenant.owner, "skill_fork", fork.id)

        used = next(event for event in item.timeline if event.kind == "last_used")
        assert used.at == NOW - timedelta(days=40)


class TestOtherTypes:
    async def test_a_routine_counts_its_read_days_from_when_they_began(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await _old_agent(tenant)
        routine = await tenant.routine(agent, created_at=NOW - timedelta(days=400))
        db.add(
            UsageAggregation(name=READ_DAYS_STARTED, aggregated_through=NOW - timedelta(days=20))
        )
        db.add(
            HousekeepingReadDay(
                organization_id=tenant.org.id,
                resource_type="routine",
                resource_id=routine.id,
                day=(NOW - timedelta(days=1)).date(),
            )
        )
        await db.flush()

        item = await _item(tenant, tenant.owner, "routine", routine.id)

        assert item.activity is not None
        assert (item.activity.primary, item.activity.secondary) == ("fires", "opened_days")
        assert item.activity.gap_reason == "tracking_started"
        assert item.activity.weeks[-1].secondary == 1
        assert item.usage is not None and item.usage.resource_id == routine.id

    async def test_a_model_profile_counts_and_prices_the_runs_under_its_label(
        self, tenant: Tenant
    ) -> None:
        profile = await _profile(tenant, days=400)
        agent = await _old_agent(tenant)
        await _run(tenant, agent, NOW - timedelta(days=2), cost="3", model_label=profile.label)

        item = await _item(tenant, tenant.owner, "model_profile", profile.id)

        assert item.activity is not None
        assert item.activity.weeks[-1].primary == 1
        assert item.monthly_cost_usd == Decimal(3)
        assert item.usage is None

    async def test_a_bot_spends_what_the_runs_answering_its_chats_cost(
        self, tenant: Tenant
    ) -> None:
        db = tenant.db
        bot = await _bot(db, tenant)
        identity = ChannelIdentity(
            platform=bot.platform, platform_user_id="u1", platform_username="p"
        )
        conversation = Conversation(organization_id=tenant.org.id, user_id=None)
        db.add_all([identity, conversation])
        await db.flush()
        answered = NOW - timedelta(days=2)
        run = await _run(tenant, await _old_agent(tenant), answered, cost="2")
        db.add_all(
            [
                ChannelSession(
                    bot_id=bot.id,
                    identity_id=identity.id,
                    platform_chat_id="c1",
                    conversation_id=conversation.id,
                ),
                Message(
                    conversation_id=conversation.id,
                    role="assistant",
                    content="hi",
                    run_id=run.id,
                    created_at=answered,
                ),
            ]
        )
        await db.flush()

        item = await _item(tenant, tenant.owner, "channel_bot", bot.id)

        assert item.usage is not None
        assert item.monthly_cost_usd == Decimal(2)

    async def test_a_suite_month_whose_grading_lost_its_price_has_no_total(
        self, tenant: Tenant
    ) -> None:
        db = tenant.db
        suites = Suites(db, tenant)
        suite = await suites.suite()
        await suites.ran(suite, days_ago=2, after_change=False, cost="1")
        result = await db.scalar(
            select(EvalSuiteResult).where(EvalSuiteResult.suite_id == suite.id)
        )
        assert result is not None
        result.created_at = NOW - timedelta(days=2)
        case = await db.scalar(
            select(EvalRunCase).where(EvalRunCase.eval_run_id == result.eval_run_id)
        )
        assert case is not None
        db.add(
            EvalRunCaseJudgeRun(
                agent_run_id=uuid.uuid4(),
                eval_run_case_id=case.id,
                organization_id=tenant.org.id,
            )
        )
        await db.flush()

        item = await _item(tenant, tenant.owner, "eval_suite", suite.id)

        assert item.monthly_costs is not None
        *earlier, current = item.monthly_costs
        assert (current.kept, current.cost_usd) == (False, None)
        assert all(month.kept for month in earlier)

    @pytest.mark.parametrize(
        ("settings", "kept_from"),
        [
            ({"run_retention_days": 30}, NOW - timedelta(days=30)),
            ({"keep_succeeded_runs": False}, NOW - timedelta(days=1)),
        ],
    )
    async def test_a_workflow_keeps_its_weeks_only_as_long_as_its_own_runs(
        self, tenant: Tenant, settings: dict[str, object], kept_from: datetime
    ) -> None:
        workflow = await tenant.workflow(settings=settings)
        workflow.created_at = NOW - timedelta(days=400)
        await tenant.db.flush()

        item = await _item(tenant, tenant.owner, "workflow", workflow.id)

        assert item.activity is not None
        assert item.activity.gap_reason == "retention"
        monday = kept_from.date() - timedelta(days=kept_from.weekday())
        assert item.activity.series_start == monday + timedelta(weeks=1)

    async def test_a_workflow_that_keeps_its_runs_has_no_gap(self, tenant: Tenant) -> None:
        workflow = await tenant.workflow()
        workflow.created_at = NOW - timedelta(days=400)
        await tenant.db.flush()

        item = await _item(tenant, tenant.owner, "workflow", workflow.id)

        assert item.activity is not None
        assert item.activity.gap_reason is None

    async def test_the_newest_history_entries_come_with_a_total(self, tenant: Tenant) -> None:
        agent = await tenant.agent(archived_days=200)
        await _suggest(tenant, "agent", agent.id)
        for _ in range(7):
            await _audit(
                tenant,
                "housekeeping.keep_recorded",
                actor=tenant.owner,
                target_type="agent",
                target_id=agent.id,
                details={"reason": "seasonal", "expires_at": None},
            )

        item = await _item(tenant, tenant.owner, "agent", agent.id)

        assert len(item.history) == 5
        assert item.history_total == 7


async def _resource(db: AsyncSession, tenant: Tenant, resource_type: str) -> uuid.UUID:
    match resource_type:
        case "watch":
            return (await tenant.watch(tenant.owner)).id
        case "workflow":
            return (await tenant.workflow()).id
        case "knowledge_base":
            return (await _base(tenant)).id
        case "skill":
            return (await _skill(db, tenant)).id
        case "channel_bot":
            return (await _bot(db, tenant)).id
        case "mcp_connection":
            return (await _server(db, tenant)).id
        case _:
            return (await Suites(db, tenant).suite()).id


@pytest.mark.parametrize(
    ("resource_type", "measures", "figures", "priced"),
    [
        ("watch", ("fires", "read_days"), {}, True),
        ("workflow", ("runs", None), {"failed": 0}, True),
        ("knowledge_base", ("syncs", "search_days"), {}, True),
        ("skill", ("uses", None), {"agents": 0}, False),
        ("channel_bot", ("messages", None), {"people": 0}, True),
        ("mcp_connection", ("calls", None), {"callers": 0}, False),
        ("eval_suite", ("eval_runs", None), {}, True),
    ],
)
async def test_each_type_draws_its_own_measures_and_figures(
    db: AsyncSession,
    tenant: Tenant,
    resource_type: str,
    measures: tuple[str, str | None],
    figures: dict[str, int],
    priced: bool,
) -> None:
    resource_id = await _resource(db, tenant, resource_type)

    item = await _item(tenant, tenant.owner, resource_type, resource_id)

    assert item.activity is not None
    assert (item.activity.primary, item.activity.secondary) == measures
    assert item.activity.figures.model_dump(exclude_none=True) == figures
    assert (item.monthly_cost_usd == Decimal(0)) == priced
    assert (item.monthly_costs is not None) == priced


async def test_a_planned_pause_and_a_keep_are_dated_on_the_timeline(tenant: Tenant) -> None:
    routine = await tenant.routine(await _old_agent(tenant), is_active=True)
    due = NOW + timedelta(days=7)
    await housekeeping_repo.add_planned_action(
        tenant.db,
        organization_id=tenant.org.id,
        resource_type="routine",
        resource_id=routine.id,
        rule="routine_unread",
        params={"days": 60},
        warned_at=NOW - timedelta(days=1),
        due_at=due,
    )
    kept_until = NOW + timedelta(days=90)
    assert tenant.owner.user_id is not None
    await housekeeping_repo.create_keep(
        tenant.db,
        organization_id=tenant.org.id,
        resource_type="routine",
        resource_id=routine.id,
        decided_by_user_id=tenant.owner.user_id,
        reason="seasonal",
        note=None,
        expires_at=kept_until,
    )

    item = await _item(tenant, tenant.owner, "routine", routine.id)

    assert item.planned_action is not None and item.planned_action.due_at == due
    assert item.keep is not None and item.keep.expires_at == kept_until
    dated = {event.kind: event.at for event in item.timeline}
    assert (dated["action_planned"], dated["kept_until"]) == (due, kept_until)
