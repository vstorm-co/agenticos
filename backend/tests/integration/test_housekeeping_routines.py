"""The routine rules against a real database: unread output, long pauses and the two patterns.

What a mock cannot show: that "unread" counts from the stored last read and the
tracking baseline, that "paused since" is the time the database recorded, that
fires, unread fires and cost are counted from the routine's own top-level runs,
that read days are recorded once a day from the last-use copy and pruned, and
that a routine of an agent flagged in the same pass is left to the agent.
"""

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent
from app.db.models.agent_run import AgentRun, RunStatus
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.housekeeping import (
    READ_DAYS_STARTED,
    HousekeepingFinding,
    HousekeepingReadDay,
)
from app.db.models.resource_last_use import ResourceLastUse, UsageAggregation
from app.db.models.watch import Watch
from app.repositories import agent_run_repo
from app.schemas.housekeeping import HousekeepingSettingsUpdate
from app.services.housekeeping import HousekeepingService, answer_fingerprint
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago, _open

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _live(tenant: Tenant, agent: Agent, **fields: object) -> AgentTrigger:
    return await tenant.routine(agent, is_active=True, created_at=_days_ago(200), **fields)


async def _read(
    db: AsyncSession, tenant: Tenant, resource_type: str, rid: uuid.UUID, at: datetime
) -> None:
    row = await db.scalar(
        select(ResourceLastUse).where(
            ResourceLastUse.resource_type == resource_type, ResourceLastUse.resource_id == rid
        )
    )
    if row is None:
        db.add(
            ResourceLastUse(
                organization_id=tenant.org.id,
                resource_type=resource_type,
                resource_id=rid,
                last_used_at=at,
            )
        )
    else:
        row.last_used_at = at
    await db.flush()


async def _paused_since(
    db: AsyncSession, model: type[AgentTrigger] | type[Watch], rid: uuid.UUID, days: int
) -> None:
    await db.execute(update(model).where(model.id == rid).values(paused_at=_days_ago(days)))
    await db.flush()


async def _fire(
    db: AsyncSession,
    tenant: Tenant,
    trigger: AgentTrigger,
    *,
    days_ago: float,
    cost: str = "0.10",
    answer: str | None = None,
    status: RunStatus = RunStatus.COMPLETED,
) -> AgentRun:
    started = NOW - timedelta(days=days_ago)
    run = await agent_run_repo.create_run(
        db,
        organization_id=tenant.org.id,
        agent_id=trigger.agent_id,
        agent_version_id=None,
        user_id=tenant.owner.user_id,
        conversation_id=None,
        surface="web",
        model_label="m",
        started_at=started,
    )
    run.status = status.value
    run.trigger_id = trigger.id
    run.ended_at = started + timedelta(minutes=1)
    run.cost_usd = Decimal(cost)
    run.answer_fingerprint = None if answer is None else answer_fingerprint(answer)
    await db.flush()
    return run


async def _read_days(db: AsyncSession, tenant: Tenant, rid: uuid.UUID, *days: int) -> None:
    for days_ago in days:
        db.add(
            HousekeepingReadDay(
                organization_id=tenant.org.id,
                resource_type="routine",
                resource_id=rid,
                day=(NOW - timedelta(days=days_ago)).date(),
            )
        )
    await db.flush()


async def _reads_started(db: AsyncSession, days_ago: int | None) -> None:
    await db.execute(delete(UsageAggregation).where(UsageAggregation.name == READ_DAYS_STARTED))
    if days_ago is not None:
        db.add(UsageAggregation(name=READ_DAYS_STARTED, aggregated_through=_days_ago(days_ago)))
    await db.flush()


async def _finding(db: AsyncSession, rid: uuid.UUID, rule: str) -> HousekeepingFinding:
    finding = await db.scalar(
        select(HousekeepingFinding).where(
            HousekeepingFinding.resource_id == rid,
            HousekeepingFinding.rule == rule,
            HousekeepingFinding.closed_at.is_(None),
        )
    )
    assert finding is not None
    return finding


class TestUnread:
    @pytest.mark.parametrize(("days", "flagged"), [(29, False), (30, True), (31, True)])
    async def test_unread_output_counts_from_the_last_read(
        self, db: AsyncSession, tenant: Tenant, days: int, flagged: bool
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _live(tenant, agent)
        await _read(db, tenant, "routine", routine.id, _days_ago(days))

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert (("routine", routine.id, "routine_unread") in await _open(db, tenant.org)) is flagged

    async def test_the_unread_type_switches_off(self, db: AsyncSession, tenant: Tenant) -> None:
        agent = await tenant.agent(published=True)
        routine = await _live(tenant, agent)
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate({"routine_unread": {"enabled": False}}),
        )

        await service.compute(tenant.org.id, now=NOW)

        assert ("routine", routine.id, "routine_unread") not in await _open(db, tenant.org)

    async def test_a_routine_never_read_counts_from_its_creation(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        old = await _live(tenant, agent)
        young = await tenant.routine(agent, is_active=True, created_at=_days_ago(10))
        await _fire(db, tenant, old, days_ago=3, cost="2.50")

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        found = await _open(db, tenant.org)
        assert ("routine", old.id, "routine_unread") in found
        assert ("routine", young.id, "routine_unread") not in found
        finding = await _finding(db, old.id, "routine_unread")
        assert finding.reason_key == "output_unread"
        assert finding.params["last_read_at"] is None
        assert finding.estimated_monthly_usd == Decimal("2.50")

    async def test_a_paused_routine_is_not_flagged_as_unread(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await tenant.routine(agent, created_at=_days_ago(200))

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert ("routine", routine.id, "routine_unread") not in await _open(db, tenant.org)

    async def test_pausing_a_flagged_routine_settles_its_unread_suggestion_at_once(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _live(tenant, agent)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        assert [item.resource_type for item in (await service.summary(tenant.owner)).items] == [
            "routine"
        ]

        await db.execute(
            update(AgentTrigger).where(AgentTrigger.id == routine.id).values(is_active=False)
        )

        assert (await service.summary(tenant.owner)).items == []
        assert (await service.findings(tenant.owner, resource_type="routine")).total == 0
        closed = await service.reconsider(
            tenant.org.id,
            resource_type="routine",
            resource_id=routine.id,
            actor_user_id=None,
            change=None,
        )
        assert closed == 1
        assert ("routine", routine.id, "routine_unread") not in await _open(db, tenant.org)

    async def test_an_unread_watch_is_its_owners_alone(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        watch = await tenant.watch(member, is_active=True, created_at=_days_ago(90))

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        finding = await _finding(db, watch.id, "routine_unread")
        assert finding.owner_user_id == member.user_id
        assert finding.estimated_monthly_usd is None


class TestPaused:
    @pytest.mark.parametrize(("days", "flagged"), [(29, False), (30, True), (31, True)])
    async def test_paused_since_the_threshold_is_offered_for_archiving(
        self, db: AsyncSession, tenant: Tenant, days: int, flagged: bool
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await tenant.routine(agent)
        await _paused_since(db, AgentTrigger, routine.id, days)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert (("routine", routine.id, "routine_paused") in await _open(db, tenant.org)) is flagged

    async def test_a_paused_watch_and_a_disabled_type(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        watch = await tenant.watch(tenant.owner)
        await _paused_since(db, Watch, watch.id, 45)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        assert (await _finding(db, watch.id, "routine_paused")).params["days"] == 45

        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate({"routine_paused": {"enabled": False}}),
        )
        await service.compute(tenant.org.id, now=NOW)

        assert ("watch", watch.id, "routine_paused") not in await _open(db, tenant.org)


class TestCadence:
    async def _setup(
        self,
        db: AsyncSession,
        tenant: Tenant,
        *,
        fires: int,
        unread: int,
        reads: tuple[int, ...],
        created_days: int = 200,
        reads_started_days: int | None = 200,
    ) -> AgentTrigger:
        await _reads_started(db, reads_started_days)
        agent = await tenant.agent(published=True)
        routine = await tenant.routine(
            agent, is_active=True, created_at=_days_ago(created_days), interval_seconds=86400
        )
        read_runs = fires - unread
        for index in range(fires):
            # The read runs are the oldest; the last read lands just after them.
            await _fire(db, tenant, routine, days_ago=29 - index * (29 / fires), cost="0.40")
        if read_runs:
            await _read(
                db,
                tenant,
                "routine",
                routine.id,
                NOW - timedelta(days=29 - read_runs * (29 / fires) + 0.01),
            )
        await _read_days(db, tenant, routine.id, *reads)
        return routine

    async def test_a_daily_routine_read_monthly_is_offered_a_longer_cadence(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await self._setup(db, tenant, fires=30, unread=29, reads=(52,))

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        finding = await _finding(db, routine.id, "routine_cadence")
        assert finding.reason_key == "fires_more_than_read"
        assert finding.params["fires"] == 30
        assert finding.params["unread"] == 29
        assert finding.params["read_every_days"] == 30
        assert finding.params["proposed_interval_seconds"] == 30 * 86400
        assert finding.params["cost_30d"] == "12.000000"
        assert finding.params["monthly_cost"] == "12.000000"
        # Thirty fires at 0.40 each, one a month instead: 12 * (1 - 1/30).
        assert finding.estimated_monthly_usd == Decimal("11.600000")

    async def test_the_proposal_rounds_down_to_an_offered_cadence(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await self._setup(db, tenant, fires=30, unread=29, reads=(5, 15, 25, 35, 45))

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        finding = await _finding(db, routine.id, "routine_cadence")
        assert finding.params["read_every_days"] == 10
        assert finding.params["proposed_interval_seconds"] == 7 * 86400

    @pytest.mark.parametrize(
        ("created_days", "reads_started_days", "read_every", "proposed"),
        [(40, 200, 20, 14), (200, 40, 20, 14), (60, 44, 22, 14), (200, 200, 30, 30)],
    )
    async def test_the_read_interval_counts_only_the_days_observed(
        self,
        db: AsyncSession,
        tenant: Tenant,
        created_days: int,
        reads_started_days: int,
        read_every: int,
        proposed: int,
    ) -> None:
        routine = await self._setup(
            db,
            tenant,
            fires=30,
            unread=29,
            reads=(20,),
            created_days=created_days,
            reads_started_days=reads_started_days,
        )

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        finding = await _finding(db, routine.id, "routine_cadence")
        assert finding.params["read_every_days"] == read_every
        assert finding.params["proposed_interval_seconds"] == proposed * 86400

    @pytest.mark.parametrize(
        ("created_days", "reads_started_days"), [(29, 200), (200, 29), (200, None)]
    )
    async def test_a_routine_observed_for_under_a_month_is_not_judged(
        self,
        db: AsyncSession,
        tenant: Tenant,
        created_days: int,
        reads_started_days: int | None,
    ) -> None:
        routine = await self._setup(
            db,
            tenant,
            fires=29,
            unread=28,
            reads=(10,),
            created_days=created_days,
            reads_started_days=reads_started_days,
        )

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert ("routine", routine.id, "routine_cadence") not in await _open(db, tenant.org)

    @pytest.mark.parametrize(
        ("fires", "unread", "reads"),
        [
            (7, 7, (20,)),  # too few fires
            (20, 14, (20,)),  # under 75 % unread
            (20, 20, ()),  # never read in 60 days
            (30, 29, tuple(range(1, 60, 1))),  # read as often as it fires
        ],
    )
    async def test_no_suggestion_without_the_evidence(
        self,
        db: AsyncSession,
        tenant: Tenant,
        fires: int,
        unread: int,
        reads: tuple[int, ...],
    ) -> None:
        routine = await self._setup(db, tenant, fires=fires, unread=unread, reads=reads)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert ("routine", routine.id, "routine_cadence") not in await _open(db, tenant.org)

    async def test_a_routine_with_several_suggestions_counts_once_in_the_summary(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await self._setup(db, tenant, fires=30, unread=29, reads=(52,))
        await db.execute(
            update(AgentRun)
            .where(AgentRun.trigger_id == routine.id)
            .values(answer_fingerprint=answer_fingerprint("Nothing new"))
        )
        await db.flush()
        service = HousekeepingService(db)

        await service.compute(tenant.org.id, now=NOW)

        cadence = await _finding(db, routine.id, "routine_cadence")
        unchanged = await _finding(db, routine.id, "routine_unchanged")
        assert unchanged.estimated_monthly_usd is not None
        assert cadence.estimated_monthly_usd is not None
        assert unchanged.estimated_monthly_usd < cadence.estimated_monthly_usd
        [item] = (await service.summary(tenant.owner)).items
        assert item.resource_type == "routine"
        assert item.count == 1
        assert item.estimated_monthly_usd == cadence.estimated_monthly_usd
        assert item.newest_since == max(cadence.first_seen_at, unchanged.first_seen_at)

    async def test_an_event_routine_has_no_cadence_to_lower(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        routine = await self._setup(db, tenant, fires=30, unread=29, reads=(52,))
        await db.execute(
            update(AgentTrigger)
            .where(AgentTrigger.id == routine.id)
            .values(
                trigger_type="event",
                event_source="gmail",
                interval_seconds=None,
                next_fire_at=None,
            )
        )
        await db.flush()

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert ("routine", routine.id, "routine_cadence") not in await _open(db, tenant.org)


class TestUnchanged:
    async def test_five_equal_answers_suggest_a_longer_cadence_or_a_watch(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _live(tenant, agent, interval_seconds=86400)
        await _fire(db, tenant, routine, days_ago=20, answer="Something else")
        for days_ago in (5, 4, 3, 2, 1):
            await _fire(
                db, tenant, routine, days_ago=days_ago, answer=" Nothing  new\ntoday ", cost="0.20"
            )
        await _fire(db, tenant, routine, days_ago=0.5, status=RunStatus.FAILED)
        await _read(db, tenant, "routine", routine.id, NOW)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        finding = await _finding(db, routine.id, "routine_unchanged")
        assert finding.reason_key == "same_answer"
        assert finding.params["runs"] == 5
        assert finding.params["since"] == (NOW - timedelta(days=5)).isoformat()
        assert finding.params["proposed_interval_seconds"] == 7 * 86400
        assert finding.params["watch_interval_minutes"] == 1440
        assert finding.estimated_monthly_usd is not None

    async def test_a_routine_slowed_within_the_window_is_offered_longer_than_it_is_set(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _live(tenant, agent, interval_seconds=7 * 86400)
        for days_ago in range(1, 30):
            await _fire(db, tenant, routine, days_ago=days_ago, answer="Nothing new", cost="0.20")

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        finding = await _finding(db, routine.id, "routine_unchanged")
        assert finding.params["fires_every_days"] == 7.0
        assert finding.params["proposed_interval_seconds"] == 14 * 86400
        # A month at the weekly schedule, not at the daily fires it was retimed from.
        assert finding.params["monthly_cost"] == "0.857143"
        assert finding.estimated_monthly_usd == Decimal("0.428571")

    async def test_same_answers_older_than_the_fire_window_propose_no_cadence(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _live(tenant, agent, interval_seconds=86400)
        for days_ago in (45, 44, 43, 42, 41):
            await _fire(db, tenant, routine, days_ago=days_ago, answer="Nothing new")

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        finding = await _finding(db, routine.id, "routine_unchanged")
        assert "watch_interval_minutes" not in finding.params
        assert "proposed_interval_seconds" not in finding.params
        assert finding.estimated_monthly_usd is None

    async def test_an_event_routine_with_the_same_answer_is_offered_only_a_watch(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _live(
            tenant,
            agent,
            trigger_type="event",
            event_source="gmail",
            interval_seconds=None,
            next_fire_at=None,
        )
        for days_ago in (5, 4, 3, 2, 1):
            await _fire(db, tenant, routine, days_ago=days_ago, answer="Nothing new")

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        finding = await _finding(db, routine.id, "routine_unchanged")
        assert finding.params["watch_interval_minutes"] == 1440
        assert "proposed_interval_seconds" not in finding.params
        assert finding.estimated_monthly_usd is None

    @pytest.mark.parametrize(
        "answers",
        [
            ["same"] * 4,
            ["same"] * 4 + ["changed"],
            ["same"] * 4 + [None],
        ],
    )
    async def test_four_equal_answers_or_a_different_one_are_not_enough(
        self, db: AsyncSession, tenant: Tenant, answers: list[str | None]
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _live(tenant, agent)
        for index, answer in enumerate(answers):
            await _fire(db, tenant, routine, days_ago=len(answers) - index, answer=answer)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert ("routine", routine.id, "routine_unchanged") not in await _open(db, tenant.org)

    async def test_the_pattern_switches_off(self, db: AsyncSession, tenant: Tenant) -> None:
        agent = await tenant.agent(published=True)
        routine = await _live(tenant, agent)
        for days_ago in range(5):
            await _fire(db, tenant, routine, days_ago=days_ago + 1, answer="same")
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate(
                {"routine_unchanged": {"enabled": False}, "routine_cadence": {"enabled": False}}
            ),
        )

        await service.compute(tenant.org.id, now=NOW)

        assert ("routine", routine.id, "routine_unchanged") not in await _open(db, tenant.org)


class TestReadDaysAndScope:
    async def test_read_days_are_recorded_once_a_day_and_pruned(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _live(tenant, agent)
        gone = uuid.uuid4()
        await _read(db, tenant, "routine", routine.id, _days_ago(2))
        await _read_days(db, tenant, routine.id, 100)
        await _read_days(db, tenant, gone, 3)
        service = HousekeepingService(db)

        await service.compute(tenant.org.id, now=NOW)
        await service.compute(tenant.org.id, now=NOW)

        rows = (await db.scalars(select(HousekeepingReadDay))).all()
        assert [row.day for row in rows] == [_days_ago(2).date()]
        assert isinstance(rows[0].day, date)
        assert f"day={rows[0].day}" in repr(rows[0])

    async def test_a_routine_of_a_flagged_agent_is_left_to_the_agent(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        draft = await tenant.agent(created_days=90)
        routine = await _live(tenant, draft)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        found = await _open(db, tenant.org)
        assert ("agent", draft.id, "no_history") in found
        assert ("routine", routine.id, "routine_unread") not in found

    async def test_another_organizations_runs_and_reads_count_for_nothing_here(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        agent = await tenant.agent(published=True)
        routine = await _live(tenant, agent)
        other_agent = await other.agent(published=True)
        other_routine = await _live(other, other_agent)
        for days_ago in range(5):
            await _fire(db, other, other_routine, days_ago=days_ago + 1, answer="same")
        await _read(db, other, "routine", other_routine.id, NOW)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, other.org) == set()
        assert ("routine", routine.id, "routine_unchanged") not in await _open(db, tenant.org)
        assert await db.scalar(select(HousekeepingReadDay)) is None


class TestUsage:
    async def test_the_usage_card_counts_fires_and_read_days(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _live(tenant, agent)
        for days_ago in (1, 2, 40):
            await _fire(db, tenant, routine, days_ago=days_ago)
        await _read_days(db, tenant, routine.id, 1, 30, 70)

        usage = await HousekeepingService(db).usage(tenant.owner, "routine", routine.id)

        assert usage.fires_30d == 2
        assert usage.read_days_60d == 2

    async def test_an_agent_has_no_fires_or_read_days(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)

        usage = await HousekeepingService(db).usage(tenant.owner, "agent", agent.id)

        assert usage.fires_30d is None
        assert usage.read_days_60d is None
