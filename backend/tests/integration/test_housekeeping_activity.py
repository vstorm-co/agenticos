"""What the Housekeeping detail panel reads per resource: weekly series and the audit trail."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.channel_session import ChannelSession
from app.db.models.conversation import Conversation, Message, ToolCall
from app.db.models.eval_suite import EvalSuiteResult
from app.db.models.housekeeping import HousekeepingReadDay
from app.db.models.skill_usage import RunSkillUse
from app.db.models.workflow_run import WorkflowRetainedSpend
from app.repositories import agent_run_repo, housekeeping_repo
from app.repositories import housekeeping_activity as activity
from app.repositories.housekeeping import AuditSubject
from app.services.housekeeping.service import week_starts, zone_of
from app.services.retention import RetentionService
from tests.integration.test_housekeeping import Tenant
from tests.integration.test_housekeeping_channels import _bot
from tests.integration.test_housekeeping_evals import Suites
from tests.integration.test_housekeeping_history import _audit
from tests.integration.test_housekeeping_knowledge import _base, _source, _sync
from tests.integration.test_housekeeping_mcp import _server
from tests.integration.test_housekeeping_skills import _skill
from tests.integration.test_housekeeping_workflows import _run as _workflow_run

pytestmark = pytest.mark.anyio

SINCE = datetime(2026, 10, 1, tzinfo=UTC)
MONDAY = datetime(2026, 11, 2, 12, tzinfo=UTC)
"""A Monday noon, well inside the window, that every row below is placed around."""

SUNDAY_LATE = datetime(2026, 11, 8, 23, 30, tzinfo=UTC)
"""Still Sunday in UTC, already Monday in Warsaw."""


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


@pytest.fixture
async def other(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _agent_run(
    tenant: Tenant,
    agent: Agent,
    at: datetime,
    *,
    cost: str = "0",
    model_label: str = "m",
    surface: RunSurface = RunSurface.WEB,
    **fields: object,
) -> AgentRun:
    run = await agent_run_repo.create_run(
        tenant.db,
        organization_id=tenant.org.id,
        agent_id=agent.id,
        agent_version_id=None,
        user_id=tenant.owner.user_id,
        conversation_id=None,
        surface=surface.value,
        model_label=model_label,
        started_at=at,
    )
    run.cost_usd = Decimal(cost)
    for name, value in fields.items():
        setattr(run, name, value)
    await tenant.db.flush()
    return run


def _week(at: datetime) -> date:
    return (at - timedelta(days=at.weekday())).date()


class TestAgentRuns:
    async def test_counts_uses_on_a_model_and_bills_a_builder_test_but_not_an_eval(
        self, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        await _agent_run(tenant, agent, MONDAY, cost="1.00", model_label="big")
        await _agent_run(tenant, agent, MONDAY, cost="0.50", model_label="small")
        await _agent_run(tenant, agent, MONDAY, cost="0.25", is_test=True)
        await _agent_run(tenant, agent, MONDAY, cost="9.00", surface=RunSurface.EVAL)
        await _agent_run(tenant, agent, MONDAY - timedelta(days=60), cost="5.00")

        buckets = await activity.agent_runs(
            tenant.db,
            organization_id=tenant.org.id,
            agent_id=agent.id,
            since=SINCE,
            grain="week",
            zone="UTC",
            model_label="big",
        )

        assert buckets == {MONDAY.date(): activity.Bucket(count=2, flagged=1, cost=Decimal("1.75"))}

    async def test_a_week_starts_on_the_readers_own_monday(self, tenant: Tenant) -> None:
        agent = await tenant.agent()
        await _agent_run(tenant, agent, SUNDAY_LATE)

        async def bucketed(zone: str) -> set[date]:
            buckets = await activity.agent_runs(
                tenant.db,
                organization_id=tenant.org.id,
                agent_id=agent.id,
                since=SINCE,
                grain="week",
                zone=zone,
                model_label=None,
            )
            return set(buckets)

        assert await bucketed("UTC") == {date(2026, 11, 2)}
        assert await bucketed("Europe/Warsaw") == {date(2026, 11, 9)}

    async def test_a_month_bucket_is_the_first_of_the_month(self, tenant: Tenant) -> None:
        agent = await tenant.agent()
        await _agent_run(tenant, agent, MONDAY, cost="2")
        await _agent_run(tenant, agent, MONDAY + timedelta(days=10), cost="3")

        buckets = await activity.agent_runs(
            tenant.db,
            organization_id=tenant.org.id,
            agent_id=agent.id,
            since=SINCE,
            grain="month",
            zone="UTC",
            model_label=None,
        )

        assert buckets == {date(2026, 11, 1): activity.Bucket(count=2, cost=Decimal(5))}

    async def test_another_organizations_runs_are_not_read(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        await _agent_run(tenant, agent, MONDAY)

        buckets = await activity.agent_runs(
            db,
            organization_id=uuid.uuid4(),
            agent_id=agent.id,
            since=SINCE,
            grain="week",
            zone="UTC",
            model_label=None,
        )

        assert buckets == {}


class TestRoutineFires:
    async def test_a_routine_counts_its_own_runs_and_pays_for_its_children(
        self, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        routine = await tenant.routine(agent)
        fire = await _agent_run(tenant, agent, MONDAY, cost="1", trigger_id=routine.id)
        await _agent_run(
            tenant, agent, MONDAY, cost="2", trigger_id=routine.id, parent_run_id=fire.id
        )
        await _agent_run(tenant, agent, MONDAY, cost="4")

        buckets = await activity.routine_fires(
            tenant.db,
            organization_id=tenant.org.id,
            resource_type="routine",
            resource_id=routine.id,
            since=SINCE,
            grain="week",
            zone="UTC",
        )

        assert buckets == {MONDAY.date(): activity.Bucket(count=1, cost=Decimal(3))}

    async def test_a_watch_is_found_by_where_its_runs_came_from(self, tenant: Tenant) -> None:
        agent = await tenant.agent()
        watch_id = uuid.uuid4()
        for kind in ("watch", "trigger"):
            await _agent_run(
                tenant,
                agent,
                MONDAY,
                cost="1",
                routine_kind=kind,
                routine_origin_id=watch_id,
                routine_policy={},
            )

        buckets = await activity.routine_fires(
            tenant.db,
            organization_id=tenant.org.id,
            resource_type="watch",
            resource_id=watch_id,
            since=SINCE,
            grain="week",
            zone="UTC",
        )

        assert buckets == {MONDAY.date(): activity.Bucket(count=1, cost=Decimal(1))}


async def test_a_model_profile_counts_the_runs_made_under_its_label(tenant: Tenant) -> None:
    agent = await tenant.agent()
    parent = await _agent_run(tenant, agent, MONDAY, cost="1", model_label="fast")
    await _agent_run(tenant, agent, MONDAY, cost="2", model_label="fast", parent_run_id=parent.id)
    await _agent_run(tenant, agent, MONDAY, cost="4", model_label="slow")

    buckets = await activity.profile_runs(
        tenant.db,
        organization_id=tenant.org.id,
        model_label="fast",
        since=SINCE,
        grain="week",
        zone="UTC",
    )

    assert buckets == {MONDAY.date(): activity.Bucket(count=2, cost=Decimal(1))}


async def test_a_workflow_counts_retained_runs_and_flags_failures_but_not_tests(
    tenant: Tenant,
) -> None:
    workflow = await tenant.workflow()
    now = datetime.now(UTC)
    await _workflow_run(tenant, workflow, days_ago=1)
    await _workflow_run(tenant, workflow, days_ago=1, status="failed")
    await _workflow_run(tenant, workflow, days_ago=1, mode="test", status="failed")
    tenant.db.add(
        WorkflowRetainedSpend(
            run_id=uuid.uuid4(),
            organization_id=tenant.org.id,
            workflow_id=workflow.id,
            admitted_at=now - timedelta(days=1),
            cost_usd=Decimal("0.10"),
        )
    )
    await tenant.db.flush()

    buckets = await activity.workflow_runs(
        tenant.db,
        organization_id=tenant.org.id,
        workflow_id=workflow.id,
        since=now - timedelta(days=30),
        grain="month",
        zone="UTC",
    )

    assert sum(bucket.count for bucket in buckets.values()) == 3
    assert sum(bucket.flagged for bucket in buckets.values()) == 1
    assert sum(bucket.cost for bucket in buckets.values()) == Decimal("0.10")


async def test_read_days_are_counted_per_bucket_of_their_own_type(tenant: Tenant) -> None:
    rid = uuid.uuid4()
    for day, kind in (
        (date(2026, 11, 2), "routine"),
        (date(2026, 11, 4), "routine"),
        (date(2026, 11, 9), "routine"),
        (date(2026, 11, 2), "watch"),
        (date(2026, 9, 1), "routine"),
    ):
        tenant.db.add(
            HousekeepingReadDay(
                organization_id=tenant.org.id, resource_type=kind, resource_id=rid, day=day
            )
        )
    await tenant.db.flush()

    buckets = await activity.read_days(
        tenant.db,
        organization_id=tenant.org.id,
        resource_type="routine",
        resource_id=rid,
        since=SINCE.date(),
        grain="week",
    )

    assert buckets == {
        date(2026, 11, 2): activity.Bucket(count=2),
        date(2026, 11, 9): activity.Bucket(count=1),
    }


async def test_a_knowledge_base_counts_its_syncs_and_their_embedding_spend(
    tenant: Tenant,
) -> None:
    base = await _base(tenant)
    other = await _base(tenant)
    source = await _source(tenant, base)
    await _sync(tenant, source, days_ago=1, spent="0.20")
    await _sync(tenant, source, days_ago=1, by_hand=True)
    await _sync(tenant, await _source(tenant, other), days_ago=1, spent="5")
    since = datetime.now(UTC) - timedelta(days=30)

    syncs = await activity.syncs(
        tenant.db,
        organization_id=tenant.org.id,
        knowledge_base_id=base.id,
        since=since,
        grain="month",
        zone="UTC",
    )
    spend = await activity.sync_spend(
        tenant.db,
        organization_id=tenant.org.id,
        knowledge_base_id=base.id,
        since=since,
        grain="month",
        zone="UTC",
    )

    assert sum(bucket.count for bucket in syncs.values()) == 2
    assert sum(bucket.cost for bucket in spend.values()) == Decimal("0.20")


class TestSkillUses:
    async def test_a_use_is_a_counted_run_that_loaded_the_skill_or_read_its_files(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        skill = await _skill(db, tenant)
        busy, quiet = await tenant.agent(), await tenant.agent()

        async def used(
            agent: Agent, *, loaded: bool = True, reads: int = 0, is_test: bool = False
        ) -> None:
            fired = await _agent_run(tenant, agent, MONDAY, is_test=is_test)
            db.add(
                RunSkillUse(
                    organization_id=tenant.org.id,
                    run_id=fired.id,
                    agent_id=agent.id,
                    skill_id=skill.id,
                    projected=True,
                    loaded=loaded,
                    resource_reads=reads,
                    created_at=MONDAY,
                )
            )
            await db.flush()

        await used(busy)
        await used(busy, loaded=False, reads=2)
        await used(quiet)
        await used(busy, loaded=False)
        await used(busy, is_test=True)

        buckets = await activity.skill_uses(
            db,
            organization_id=tenant.org.id,
            skill_id=skill.id,
            since=SINCE,
            grain="week",
            zone="UTC",
        )
        top = await activity.skill_top_agents(
            db, organization_id=tenant.org.id, skill_id=skill.id, since=SINCE
        )

        assert buckets == {MONDAY.date(): activity.Bucket(count=3)}
        assert top == [(busy.id, 2), (quiet.id, 1)]


class TestBots:
    async def _wrote(
        self,
        tenant: Tenant,
        bot: ChannelBot,
        *,
        people: int,
        cost: str = "0",
    ) -> None:
        db = tenant.db
        agent = await tenant.agent()
        for _ in range(people):
            identity = ChannelIdentity(
                platform=bot.platform, platform_user_id=uuid.uuid4().hex, platform_username="p"
            )
            conversation = Conversation(organization_id=tenant.org.id, user_id=None)
            db.add_all([identity, conversation])
            await db.flush()
            db.add(
                ChannelSession(
                    bot_id=bot.id,
                    identity_id=identity.id,
                    platform_chat_id=uuid.uuid4().hex,
                    conversation_id=conversation.id,
                )
            )
            run = await _agent_run(tenant, agent, MONDAY, cost=cost)
            await _agent_run(tenant, agent, MONDAY, cost=cost, parent_run_id=run.id)
            for role, by in (("user", identity.id), ("user", identity.id), ("assistant", None)):
                db.add(
                    Message(
                        conversation_id=conversation.id,
                        role=role,
                        content="hi",
                        channel_identity_id=by,
                        run_id=run.id if role == "assistant" else None,
                        created_at=MONDAY,
                    )
                )
            db.add(
                Message(
                    conversation_id=conversation.id,
                    role="assistant",
                    content="again",
                    run_id=run.id,
                    created_at=MONDAY,
                )
            )
            await db.flush()

    async def test_a_bot_counts_what_people_wrote_who_wrote_it_and_what_answering_cost(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        bot, other = await _bot(db, tenant), await _bot(db, tenant)
        await self._wrote(tenant, bot, people=2, cost="1")
        await self._wrote(tenant, other, people=1, cost="7")

        messages = await activity.bot_messages(
            db,
            organization_id=tenant.org.id,
            bot_id=bot.id,
            since=SINCE,
            grain="week",
            zone="UTC",
        )
        people = await activity.bot_people(
            db, organization_id=tenant.org.id, bot_id=bot.id, since=SINCE
        )
        spend = await activity.bot_spend(
            db,
            organization_id=tenant.org.id,
            bot_id=bot.id,
            since=SINCE,
            grain="week",
            zone="UTC",
        )

        assert messages == {MONDAY.date(): activity.Bucket(count=4)}
        assert people == 2
        assert spend == {MONDAY.date(): activity.Bucket(cost=Decimal(2))}

    async def test_another_organization_reads_nothing_of_a_bot(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        bot = await _bot(db, tenant)
        await self._wrote(tenant, bot, people=1)

        assert (
            await activity.bot_people(db, organization_id=uuid.uuid4(), bot_id=bot.id, since=SINCE)
            == 0
        )


async def test_an_mcp_connection_counts_the_calls_and_callers_in_this_organization(
    db: AsyncSession, tenant: Tenant
) -> None:
    server = await _server(db, tenant)
    elsewhere = await Tenant(db).setup()

    async def called(where: Tenant, *, times: int, is_test: bool = False) -> None:
        agent = await where.agent()
        conversation = Conversation(organization_id=where.org.id, user_id=where.owner.user_id)
        db.add(conversation)
        await db.flush()
        fired = await _agent_run(
            where, agent, MONDAY, conversation_id=conversation.id, is_test=is_test
        )
        message = Message(
            conversation_id=conversation.id, role="assistant", content="ok", run_id=fired.id
        )
        db.add(message)
        await db.flush()
        for _ in range(times):
            db.add(
                ToolCall(
                    message_id=message.id,
                    tool_call_id=uuid.uuid4().hex,
                    tool_name="search",
                    args={},
                    started_at=MONDAY,
                    mcp_connection_id=server.id,
                )
            )
        await db.flush()

    await called(tenant, times=2)
    await called(tenant, times=1)
    await called(tenant, times=5, is_test=True)
    await called(elsewhere, times=3)

    calls = await activity.mcp_calls(
        db,
        organization_id=tenant.org.id,
        connection_id=server.id,
        since=SINCE,
        grain="week",
        zone="UTC",
    )
    callers = await activity.mcp_callers(
        db, organization_id=tenant.org.id, connection_id=server.id, since=SINCE
    )

    assert calls == {MONDAY.date(): activity.Bucket(count=3)}
    assert callers == 2


async def test_an_eval_suite_lists_the_eval_runs_it_started_by_bucket(
    db: AsyncSession, tenant: Tenant
) -> None:
    suites = Suites(db, tenant)
    suite = await suites.suite()
    await suites.ran(suite, days_ago=1, after_change=None)
    await suites.ran(suite, days_ago=1, after_change=None)
    await db.execute(
        update(EvalSuiteResult)
        .where(EvalSuiteResult.suite_id == suite.id)
        .values(created_at=MONDAY)
    )

    runs = await activity.suite_runs(
        db,
        organization_id=tenant.org.id,
        suite_id=suite.id,
        since=SINCE,
        grain="week",
        zone="UTC",
    )

    assert list(runs) == [MONDAY.date()]
    assert len(runs[MONDAY.date()]) == 2


async def test_an_agents_versions_name_the_model_profile_each_served_in_its_own_organization(
    db: AsyncSession, tenant: Tenant, other: Tenant
) -> None:
    agent = await tenant.agent()
    profile = uuid.uuid4()
    for number, spec, at in (
        (2, {"model_profile_id": str(profile)}, MONDAY),
        (1, {}, MONDAY - timedelta(days=7)),
    ):
        db.add(
            AgentVersion(
                agent_id=agent.id,
                organization_id=tenant.org.id,
                version=number,
                spec=spec,
                created_at=at,
            )
        )
    await db.flush()

    db.add(
        AgentVersion(
            agent_id=agent.id,
            organization_id=other.org.id,
            version=3,
            spec={"model_profile_id": str(uuid.uuid4())},
            created_at=MONDAY - timedelta(days=30),
        )
    )
    await db.flush()

    assert await activity.published_models(
        db, organization_id=tenant.org.id, agent_id=agent.id
    ) == [
        (MONDAY - timedelta(days=7), None),
        (MONDAY, str(profile)),
    ]
    assert await activity.first_published(
        db, organization_id=tenant.org.id, resource_type="agent", resource_id=agent.id
    ) == MONDAY - timedelta(days=7)
    assert await activity.first_published(
        db, organization_id=other.org.id, resource_type="agent", resource_id=agent.id
    ) == MONDAY - timedelta(days=30)


class TestAuditSubject:
    async def test_an_agent_reads_its_own_entries_and_a_routine_reads_its_own_on_the_agent(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        routine = await tenant.routine(agent)
        other = await tenant.routine(agent)
        await _audit(
            tenant, "agent.published", actor=tenant.owner, target_type="agent", target_id=agent.id
        )
        for trigger in (routine, other):
            await _audit(
                tenant,
                "agent.trigger_disabled",
                actor=tenant.owner,
                target_type="agent",
                target_id=agent.id,
                details={"trigger_id": str(trigger.id)},
            )

        of_agent = await housekeeping_repo.last_change(
            db,
            organization_id=tenant.org.id,
            subject=AuditSubject(resource_type="agent", resource_id=agent.id),
        )
        of_routine = await housekeeping_repo.last_change(
            db,
            organization_id=tenant.org.id,
            subject=AuditSubject(
                resource_type="routine", resource_id=routine.id, parent_id=agent.id
            ),
        )

        assert of_agent is not None and of_agent.action == "agent.published"
        assert of_routine is not None
        assert of_routine.details == {"trigger_id": str(routine.id)}

    async def test_a_housekeeping_decision_is_not_a_change_to_the_resource(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        subject = AuditSubject(resource_type="agent", resource_id=agent.id)
        await _audit(
            tenant, "housekeeping.kept", actor=tenant.owner, target_type="agent", target_id=agent.id
        )

        assert (
            await housekeeping_repo.last_change(db, organization_id=tenant.org.id, subject=subject)
            is None
        )

    async def test_a_knowledge_base_reads_what_was_done_to_its_sources_deleted_or_not(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base, other = await _base(tenant), await _base(tenant)
        for owner_base, source_id in ((base, uuid.uuid4()), (other, uuid.uuid4())):
            await _audit(
                tenant,
                "sync_source.deleted",
                actor=tenant.owner,
                target_type="sync_source",
                target_id=source_id,
                details={"knowledge_base_id": str(owner_base.id)},
            )

        found = await housekeeping_repo.last_change(
            db,
            organization_id=tenant.org.id,
            subject=AuditSubject(resource_type="knowledge_base", resource_id=base.id),
        )

        assert found is not None and found.details == {"knowledge_base_id": str(base.id)}


async def test_week_starts_reaches_back_as_many_weeks_as_asked() -> None:
    starts = week_starts(MONDAY, zone_of("Europe/Warsaw"), weeks=13)

    assert len(starts) == 13
    assert starts[-1].date() == date(2026, 11, 2)
    assert starts[0].date() == date(2026, 8, 10)


async def test_effective_days_reads_an_organizations_retention_without_a_gate(
    db: AsyncSession, tenant: Tenant
) -> None:
    tenant.org.retention_days = {"runs": 90}
    await db.flush()

    service = RetentionService(db)

    assert await service.effective_days(tenant.org.id, "runs") == 90
    assert await service.effective_days(tenant.org.id, "conversations") is None
    with pytest.raises(NotFoundError):
        await service.effective_days(uuid.uuid4(), "runs")
