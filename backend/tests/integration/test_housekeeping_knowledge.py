"""The knowledge rules against a real database: unsearched bases and the two sync patterns.

What a mock cannot show: that "not searched" counts from the stored last search
and leaves a base an agent binds alone, that only finished scheduled syncs are
counted, that a saving comes only from spend linked to the base's syncs, and that
a finding reaches only whoever may write to the base.
"""

import uuid
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.permissions import AuthContext
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_environment import AgentEnvironment
from app.db.models.agent_run import RunStatus, RunSurface
from app.db.models.housekeeping import HousekeepingFinding, HousekeepingReadDay
from app.db.models.ingestion_spend import IngestionSpend
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.knowledge_gap import KnowledgeSearch
from app.db.models.resource_grant import GrantLevel, ResourceGrant
from app.db.models.resource_last_use import ResourceLastUse
from app.db.models.sync_log import SyncLog
from app.db.models.sync_source import SyncSource
from app.repositories import agent_run_repo, resource_last_use_repo
from app.schemas.housekeeping import HousekeepingKeepCreate, HousekeepingSettingsUpdate
from app.services.housekeeping import HousekeepingService
from app.services.usage import UsageService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago, _open
from tests.integration.test_housekeeping_routines import _reads_started

pytestmark = pytest.mark.anyio

_PLUS_TWO = timezone(timedelta(hours=2))


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _base(
    tenant: Tenant,
    *,
    scope: str = "org",
    owner: AuthContext | None = None,
    is_default: bool = False,
    archived_days: int | None = None,
    created_days: int = 200,
) -> KnowledgeBase:
    base = KnowledgeBase(
        name=f"Handbook {uuid.uuid4().hex[:6]}",
        scope=scope,
        collection_name=f"kb_{uuid.uuid4().hex[:8]}",
        embedding_model="m",
        embedding_dim=3,
        embedding_provider="openrouter",
        organization_id=tenant.org.id,
        owner_user_id=(owner or tenant.owner).user_id,
        visibility="org",
        is_default=is_default,
        archived_at=None if archived_days is None else _days_ago(archived_days),
        created_at=_days_ago(created_days),
    )
    tenant.db.add(base)
    await tenant.db.flush()
    return base


async def _source(
    tenant: Tenant, base: KnowledgeBase, *, schedule: int | None = 60, active: bool = True
) -> SyncSource:
    source = SyncSource(
        organization_id=tenant.org.id,
        name=f"Drive {uuid.uuid4().hex[:4]}",
        connector_type="gdrive",
        collection_name=base.collection_name,
        knowledge_base_id=base.id,
        config={},
        schedule_minutes=schedule,
        is_active=active,
    )
    tenant.db.add(source)
    await tenant.db.flush()
    return source


async def _sync(
    tenant: Tenant,
    source: SyncSource,
    *,
    days_ago: float,
    changed: int = 0,
    status: str = "done",
    by_hand: bool = False,
    by_command: bool = False,
    spent: str | None = None,
) -> SyncLog:
    started = NOW - timedelta(days=days_ago)
    log = SyncLog(
        source=source.connector_type,
        collection_name=source.collection_name or "",
        sync_source_id=source.id,
        organization_id=tenant.org.id,
        knowledge_base_id=source.knowledge_base_id,
        status=status,
        ingested=changed,
        started_at=started,
        completed_at=None if status == "running" else started + timedelta(minutes=1),
        triggered_by_user_id=tenant.owner.user_id if by_hand else None,
        scheduled=not (by_hand or by_command),
    )
    tenant.db.add(log)
    await tenant.db.flush()
    if spent is not None:
        await _spend(tenant, spent, sync_log_id=log.id, at=started)
    return log


async def _spend(tenant: Tenant, cost: str, *, sync_log_id: uuid.UUID | None, at: datetime) -> None:
    tenant.db.add(
        IngestionSpend(
            organization_id=tenant.org.id,
            model="m",
            input_tokens=1,
            output_tokens=0,
            cost_usd=Decimal(cost),
            cost_is_partial=False,
            sync_log_id=sync_log_id,
            created_at=at,
        )
    )
    await tenant.db.flush()


async def _searched_at(tenant: Tenant, base: KnowledgeBase, at: datetime) -> None:
    tenant.db.add(
        ResourceLastUse(
            organization_id=tenant.org.id,
            resource_type="knowledge_base",
            resource_id=base.id,
            last_used_at=at,
        )
    )
    await tenant.db.flush()


async def _search_days(tenant: Tenant, base: KnowledgeBase, *days: int) -> None:
    for days_ago in days:
        tenant.db.add(
            HousekeepingReadDay(
                organization_id=tenant.org.id,
                resource_type="knowledge_base",
                resource_id=base.id,
                day=(NOW - timedelta(days=days_ago)).date(),
            )
        )
    await tenant.db.flush()


async def _bind(
    tenant: Tenant, base: KnowledgeBase, *, archived: bool = False, created_days: int = 0
) -> Agent:
    agent = await tenant.agent(archived_days=10 if archived else None, created_days=created_days)
    agent.draft_spec = {"collection_ids": [str(base.id)]}
    if archived:
        agent.status = "archived"
    await tenant.db.flush()
    return agent


def _spec(*bases: KnowledgeBase) -> dict[str, object]:
    return AgentSpec(name="Support").model_dump(mode="json") | {
        "collection_ids": [str(base.id) for base in bases]
    }


async def _serve(tenant: Tenant, spec: dict[str, object]) -> Agent:
    """An agent whose draft binds nothing and whose served version holds `spec`."""
    agent = await tenant.agent()
    agent.draft_spec = _spec()
    version = AgentVersion(agent_id=agent.id, organization_id=tenant.org.id, version=1, spec=spec)
    tenant.db.add(version)
    await tenant.db.flush()
    tenant.db.add(
        AgentEnvironment(
            organization_id=tenant.org.id,
            agent_id=agent.id,
            name="production",
            version_id=version.id,
            is_default=True,
        )
    )
    await tenant.db.flush()
    return agent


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


async def _compute(db: AsyncSession, tenant: Tenant) -> set[tuple[str, uuid.UUID, str]]:
    await HousekeepingService(db).compute(tenant.org.id, now=NOW)
    return await _open(db, tenant.org)


async def _switch_off(db: AsyncSession, tenant: Tenant, **settings: object) -> None:
    await HousekeepingService(db).update_settings(
        tenant.owner, HousekeepingSettingsUpdate.model_validate(settings)
    )


class TestUnsearched:
    @pytest.mark.parametrize(("days", "flagged"), [(59, False), (60, True), (61, True)])
    async def test_unsearched_counts_from_the_last_search(
        self, db: AsyncSession, tenant: Tenant, days: int, flagged: bool
    ) -> None:
        base = await _base(tenant)
        source = await _source(tenant, base)
        await _searched_at(tenant, base, _days_ago(days))

        found = await _compute(db, tenant)

        assert (("knowledge_base", base.id, "knowledge_unsearched") in found) is flagged
        if flagged:
            finding = await _finding(db, base.id, "knowledge_unsearched")
            assert finding.reason_key == "not_searched"
            assert finding.params["days"] == days
            assert finding.params["scheduled_sources"] == 1
            assert finding.params["source_ids"] == [str(source.id)]
            assert finding.params["is_default"] is False
            assert finding.owner_user_id is None

    async def test_a_base_synced_by_hand_alone_or_paused_is_not_judged(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        by_hand = await _base(tenant)
        await _source(tenant, by_hand, schedule=None)
        paused = await _base(tenant)
        await _source(tenant, paused, active=False)
        filled = await _base(tenant)

        found = await _compute(db, tenant)

        assert found == set()
        assert {by_hand.id, paused.id, filled.id}.isdisjoint({rid for _, rid, _ in found})

    async def test_a_base_waits_behind_any_flagged_agent_that_binds_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        behind, shared, in_use, bound_to_archived, served_by_archived = [
            await _base(tenant) for _ in range(5)
        ]
        for base in (behind, shared, in_use, bound_to_archived, served_by_archived):
            await _source(tenant, base)
        forgotten = await _bind(tenant, behind, created_days=200)
        await _bind(tenant, shared, created_days=200)
        await _bind(tenant, shared)
        await _bind(tenant, in_use)
        await _bind(tenant, bound_to_archived, archived=True)
        retired = await _serve(tenant, _spec(served_by_archived))
        retired.status = "archived"
        retired.archived_at = _days_ago(10)
        await tenant.db.flush()

        found = await _compute(db, tenant)

        assert ("agent", forgotten.id, "no_history") in found
        flagged = {rid for _, rid, rule in found if rule == "knowledge_unsearched"}
        assert flagged.isdisjoint({behind.id, shared.id})
        assert {in_use.id, bound_to_archived.id, served_by_archived.id} <= flagged

    async def test_a_binding_through_a_valid_draft_a_served_version_or_a_broken_spec_counts(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        drafted, served, named_by_broken, unbound = [await _base(tenant) for _ in range(4)]
        for base in (drafted, served, named_by_broken, unbound):
            await _source(tenant, base)
        drafting = await tenant.agent(created_days=200)
        drafting.draft_spec = _spec(drafted)
        serving = await _serve(tenant, _spec(served))
        serving.created_at = _days_ago(200)
        broken = await tenant.agent(created_days=200)
        broken.draft_spec = {"collection_ids": [str(named_by_broken.id)], "name": 7}
        await tenant.db.flush()

        found = await _compute(db, tenant)

        flagged = {rid for _, rid, rule in found if rule == "knowledge_unsearched"}
        assert flagged.isdisjoint({drafted.id, served.id, named_by_broken.id})
        assert unbound.id in flagged

    async def test_the_default_base_is_flagged_and_says_so(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant, is_default=True)
        await _source(tenant, base)

        await _compute(db, tenant)

        assert (await _finding(db, base.id, "knowledge_unsearched")).params["is_default"] is True

    async def test_the_cost_is_only_the_spend_linked_to_its_syncs(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        linked = await _base(tenant)
        source = await _source(tenant, linked)
        await _sync(tenant, source, days_ago=3, spent="1.25")
        await _sync(tenant, source, days_ago=40, spent="9.00")
        await _spend(tenant, "5.00", sync_log_id=None, at=_days_ago(2))
        unlinked = await _base(tenant)
        await _source(tenant, unlinked)

        await _compute(db, tenant)

        assert (await _finding(db, linked.id, "knowledge_unsearched")).estimated_monthly_usd == (
            Decimal("1.25")
        )
        assert (await _finding(db, unlinked.id, "knowledge_unsearched")).estimated_monthly_usd is (
            None
        )

    async def test_a_personal_base_is_its_owners_alone(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        personal = await _base(tenant, scope="personal", owner=member)
        await _source(tenant, personal)

        await _compute(db, tenant)

        assert (await _finding(db, personal.id, "knowledge_unsearched")).owner_user_id == (
            member.user_id
        )
        service = HousekeepingService(db)
        assert {f.resource_id for f in (await service.findings(member)).items} == {personal.id}
        assert personal.id not in {
            f.resource_id for f in (await service.findings(tenant.owner)).items
        }

    async def test_the_type_switches_off(self, db: AsyncSession, tenant: Tenant) -> None:
        base = await _base(tenant)
        await _source(tenant, base)
        await _switch_off(db, tenant, knowledge_base={"enabled": False})

        assert await _compute(db, tenant) == set()


class TestCadence:
    async def _setup(
        self,
        tenant: Tenant,
        *,
        syncs: int,
        search_days: tuple[int, ...],
        schedule: int = 60,
        created_days: int = 200,
        reads_started_days: int | None = 200,
    ) -> tuple[KnowledgeBase, SyncSource]:
        await _reads_started(tenant.db, reads_started_days)
        base = await _base(tenant, created_days=created_days)
        await _searched_at(tenant, base, _days_ago(1))
        source = await _source(tenant, base, schedule=schedule)
        for index in range(syncs):
            await _sync(tenant, source, days_ago=29 * index / syncs + 0.1, changed=1)
        await _search_days(tenant, base, *search_days)
        return base, source

    async def test_a_base_searched_rarely_is_offered_a_weekly_sync(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base, source = await self._setup(tenant, syncs=20, search_days=(1, 8, 15, 22))

        await _compute(db, tenant)

        finding = await _finding(db, base.id, "kb_sync_cadence")
        assert finding.reason_key == "synced_more_than_searched"
        assert finding.params["source_id"] == str(source.id)
        assert finding.params["source_name"] == source.name
        assert finding.params["schedule_minutes"] == 60
        assert finding.params["proposed_schedule_minutes"] == 10080
        assert finding.params["syncs"] == 20
        assert finding.params["search_days"] == 4
        assert finding.params["syncs_avoided"] == 20
        assert "cost_30d" not in finding.params
        assert finding.estimated_monthly_usd is None

    async def test_a_base_searched_more_often_is_offered_a_daily_sync(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base, _ = await self._setup(tenant, syncs=20, search_days=(1, 2, 3, 4, 5))

        await _compute(db, tenant)

        finding = await _finding(db, base.id, "kb_sync_cadence")
        assert finding.params["proposed_schedule_minutes"] == 1440
        assert finding.params["syncs_avoided"] == 19

    async def test_the_saving_is_the_share_of_the_linked_spend_avoided(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base, source = await self._setup(tenant, syncs=10, search_days=())
        await _sync(tenant, source, days_ago=2, spent="10.08")

        await _compute(db, tenant)

        finding = await _finding(db, base.id, "kb_sync_cadence")
        assert finding.params["cost_30d"] == "10.080000"
        assert finding.estimated_monthly_usd == Decimal("10.020000")

    async def test_of_several_sources_the_one_avoiding_most_syncs_is_proposed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base, _ = await self._setup(tenant, syncs=6, search_days=())
        busier = await _source(tenant, base, schedule=360)
        for index in range(12):
            await _sync(tenant, busier, days_ago=index + 0.5)

        await _compute(db, tenant)

        assert (await _finding(db, base.id, "kb_sync_cadence")).params["source_id"] == str(
            busier.id
        )

    @pytest.mark.parametrize(
        ("syncs", "search_days", "schedule", "created_days", "reads_started_days"),
        [
            (5, (1, 2, 3, 4, 5), 60, 200, 200),
            (20, (1,), 1440, 200, 200),
            (20, (1,), 60, 20, 200),
            (20, (1,), 60, 200, 20),
            (20, (1,), 60, 200, None),
        ],
        ids=["searched-as-often", "already-daily", "base-too-new", "days-too-new", "no-days"],
    )
    async def test_no_suggestion_without_the_evidence(
        self,
        db: AsyncSession,
        tenant: Tenant,
        syncs: int,
        search_days: tuple[int, ...],
        schedule: int,
        created_days: int,
        reads_started_days: int | None,
    ) -> None:
        base, _ = await self._setup(
            tenant,
            syncs=syncs,
            search_days=search_days,
            schedule=schedule,
            created_days=created_days,
            reads_started_days=reads_started_days,
        )

        assert ("knowledge_base", base.id, "kb_sync_cadence") not in await _compute(db, tenant)

    async def test_syncs_by_hand_by_command_unfinished_or_older_count_for_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base, source = await self._setup(tenant, syncs=1, search_days=(1,))
        for days_ago in (2, 3, 4):
            await _sync(tenant, source, days_ago=days_ago, by_hand=True)
            await _sync(tenant, source, days_ago=days_ago, by_command=True)
            await _sync(tenant, source, days_ago=days_ago, status="running")
            await _sync(tenant, source, days_ago=days_ago, status="cancelled")
            await _sync(tenant, source, days_ago=days_ago + 31)

        assert ("knowledge_base", base.id, "kb_sync_cadence") not in await _compute(db, tenant)

    async def test_a_moved_source_brings_no_syncs_of_its_old_base(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        old, source = await self._setup(tenant, syncs=20, search_days=())
        moved = await _base(tenant)
        await _searched_at(tenant, moved, _days_ago(1))
        source.knowledge_base_id = moved.id
        source.collection_name = moved.collection_name
        await db.flush()

        found = await _compute(db, tenant)

        assert ("knowledge_base", moved.id, "kb_sync_cadence") not in found
        assert ("knowledge_base", old.id, "kb_sync_cadence") not in found

    async def test_the_pattern_switches_off(self, db: AsyncSession, tenant: Tenant) -> None:
        base, _ = await self._setup(tenant, syncs=20, search_days=())
        await _switch_off(db, tenant, kb_sync_cadence={"enabled": False})

        assert ("knowledge_base", base.id, "kb_sync_cadence") not in await _compute(db, tenant)


class TestNoopSyncs:
    async def _setup(
        self,
        tenant: Tenant,
        *,
        runs: int,
        changed_at: tuple[int, ...] = (),
        status: str = "done",
        schedule: int = 60,
    ) -> tuple[KnowledgeBase, SyncSource]:
        base = await _base(tenant)
        await _searched_at(tenant, base, _days_ago(1))
        source = await _source(tenant, base, schedule=schedule)
        for index in range(runs):
            hours_ago = runs - index
            await _sync(
                tenant,
                source,
                days_ago=hours_ago / 24,
                changed=1 if index in changed_at else 0,
                status=status,
            )
        return base, source

    @pytest.mark.parametrize(("runs", "flagged"), [(20, True), (19, False)])
    async def test_nine_syncs_in_ten_changing_nothing_suggest_syncing_less(
        self, db: AsyncSession, tenant: Tenant, runs: int, flagged: bool
    ) -> None:
        base, _ = await self._setup(tenant, runs=runs, changed_at=(0, 10))

        found = await _compute(db, tenant)

        assert (("knowledge_base", base.id, "kb_noop_sync") in found) is flagged

    async def test_too_few_syncs_or_failed_ones_are_not_idle(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        few, _ = await self._setup(tenant, runs=9)
        failing, _ = await self._setup(tenant, runs=12, status="error")

        found = await _compute(db, tenant)

        assert ("knowledge_base", few.id, "kb_noop_sync") not in found
        assert ("knowledge_base", failing.id, "kb_noop_sync") not in found

    async def test_with_fewer_than_two_changes_weekly_is_proposed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base, source = await self._setup(tenant, runs=12, changed_at=(3,))

        await _compute(db, tenant)

        finding = await _finding(db, base.id, "kb_noop_sync")
        assert finding.reason_key == "syncs_change_nothing"
        assert finding.params["source_id"] == str(source.id)
        assert finding.params["proposed_schedule_minutes"] == 10080
        assert finding.params["unchanged"] == 11

    async def test_the_proposal_follows_the_median_gap_between_changes(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        # Changes three hours apart in forty hourly syncs: every six hours is enough.
        base, _ = await self._setup(tenant, runs=40, changed_at=(0, 3, 6, 9))

        await _compute(db, tenant)

        assert (await _finding(db, base.id, "kb_noop_sync")).params[
            "proposed_schedule_minutes"
        ] == 360

    async def test_a_proposal_no_longer_than_the_schedule_is_not_made(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base, _ = await self._setup(tenant, runs=40, changed_at=(0, 3, 6, 9), schedule=360)

        assert ("knowledge_base", base.id, "kb_noop_sync") not in await _compute(db, tenant)

    async def test_the_pattern_switches_off(self, db: AsyncSession, tenant: Tenant) -> None:
        base, _ = await self._setup(tenant, runs=20)
        await _switch_off(db, tenant, kb_noop_sync={"enabled": False})

        assert ("knowledge_base", base.id, "kb_noop_sync") not in await _compute(db, tenant)


class TestArchived:
    async def test_a_base_archived_long_is_offered_for_deletion_unless_default(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        due = await _base(tenant, archived_days=181)
        early = await _base(tenant, archived_days=179)
        default = await _base(tenant, archived_days=400, is_default=True)
        personal = await _base(tenant, scope="personal", owner=member, archived_days=400)

        found = await _compute(db, tenant)

        assert ("knowledge_base", due.id, "archived_long") in found
        assert ("knowledge_base", personal.id, "archived_long") in found
        for kept in (early, default):
            assert ("knowledge_base", kept.id, "archived_long") not in found
        assert (await _finding(db, personal.id, "archived_long")).owner_user_id == member.user_id


class TestWhoSeesIt:
    async def test_a_finding_reaches_whoever_may_write_to_the_base(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        await _source(tenant, base)
        viewer = await tenant.person("viewer")
        await _compute(db, tenant)
        service = HousekeepingService(db)

        assert (await service.findings(viewer)).total == 0
        db.add(
            ResourceGrant(
                organization_id=tenant.org.id,
                subject_user_id=viewer.user_id,
                resource_type="collection",
                resource_id=base.id,
                level=GrantLevel.EDIT.value,
            )
        )
        await db.flush()

        assert [f.resource_id for f in (await service.findings(viewer)).items] == [base.id]
        assert [f.resource_id for f in (await service.findings(tenant.owner)).items] == [base.id]

    async def test_another_organizations_syncs_and_searches_count_for_nothing_here(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        base = await _base(other)
        source = await _source(other, base)
        for index in range(20):
            await _sync(other, source, days_ago=index + 0.5)

        await _compute(db, tenant)

        assert await _open(db, tenant.org) == set()
        assert await _open(db, other.org) == set()

    async def test_a_kept_base_is_not_raised_again(self, db: AsyncSession, tenant: Tenant) -> None:
        base = await _base(tenant)
        await _source(tenant, base)
        await _compute(db, tenant)
        service = HousekeepingService(db)

        await service.record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="knowledge_base",
                resource_id=base.id,
                reason="seasonal",
                duration="3m",
            ),
        )

        assert await _compute(db, tenant) == set()


MONDAY_NOON = (NOW - timedelta(days=2)).replace(hour=12, minute=0, second=0)
TUESDAY_ONE = (NOW - timedelta(days=1)).replace(hour=1, minute=0, second=0)
TUESDAY_PASS = TUESDAY_ONE.replace(hour=3)


async def _searched_in_run(tenant: Tenant, base: KnowledgeBase, at: datetime) -> None:
    agent = await tenant.agent(published=True)
    run = await agent_run_repo.create_run(
        tenant.db,
        organization_id=tenant.org.id,
        agent_id=agent.id,
        agent_version_id=agent.current_version_id,
        user_id=tenant.owner.user_id,
        conversation_id=None,
        surface=RunSurface.WEB.value,
        model_label="m",
        started_at=at,
    )
    run.status = RunStatus.COMPLETED.value
    tenant.db.add(
        KnowledgeSearch(
            organization_id=tenant.org.id,
            run_id=run.id,
            agent_id=agent.id,
            knowledge_base_ids=[base.id],
            query="refund policy",
            result_count=1,
            created_at=at,
        )
    )
    await tenant.db.flush()


async def _search_days_of(db: AsyncSession, base: KnowledgeBase) -> list[object]:
    return list(
        (
            await db.scalars(
                select(HousekeepingReadDay.day)
                .where(HousekeepingReadDay.resource_id == base.id)
                .order_by(HousekeepingReadDay.day)
            )
        ).all()
    )


class TestSearchDays:
    async def test_every_day_searched_since_the_last_pass_is_recorded(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        await _searched_in_run(tenant, base, MONDAY_NOON)
        await _searched_in_run(tenant, base, TUESDAY_ONE)

        await UsageService(db).aggregate(now=TUESDAY_PASS)
        await HousekeepingService(db).compute(tenant.org.id, now=TUESDAY_PASS)

        assert await _search_days_of(db, base) == [MONDAY_NOON.date(), TUESDAY_ONE.date()]

    async def test_a_repeated_pass_records_each_day_once(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        await _searched_in_run(tenant, base, MONDAY_NOON)
        await _searched_in_run(tenant, base, TUESDAY_ONE)
        usage, housekeeping = UsageService(db), HousekeepingService(db)

        for at in (TUESDAY_PASS, TUESDAY_PASS + timedelta(hours=1)):
            await usage.aggregate(now=at)
            await housekeeping.compute(tenant.org.id, now=at)

        assert await _search_days_of(db, base) == [MONDAY_NOON.date(), TUESDAY_ONE.date()]

    async def test_searches_recorded_outside_a_run_keep_each_day(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        usage = UsageService(db)

        await usage.record_searches(tenant.org.id, [base], user_id=None, now=MONDAY_NOON)
        await usage.record_searches(tenant.org.id, [base], user_id=None, now=TUESDAY_ONE)
        await usage.record_searches(tenant.org.id, [base], user_id=None, now=TUESDAY_ONE)
        await HousekeepingService(db).compute(tenant.org.id, now=TUESDAY_PASS)

        assert await _search_days_of(db, base) == [MONDAY_NOON.date(), TUESDAY_ONE.date()]

    async def test_a_day_is_the_utc_day_of_the_search(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        late = datetime(2026, 12, 7, 23, 30, tzinfo=UTC)

        await UsageService(db).record_searches(
            tenant.org.id, [base], user_id=None, now=late.astimezone(_PLUS_TWO)
        )

        assert await _search_days_of(db, base) == [late.date()]


class TestReadDaysAndUsage:
    async def test_search_days_are_recorded_and_those_of_a_deleted_base_pruned(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        kept = await _base(tenant)
        gone = await _base(tenant)
        await _searched_at(tenant, kept, _days_ago(1))
        await _search_days(tenant, gone, 2)
        await db.execute(delete(KnowledgeBase).where(KnowledgeBase.id == gone.id))
        await db.flush()

        await _compute(db, tenant)

        days = (await db.scalars(select(HousekeepingReadDay))).all()
        assert [(day.resource_type, day.resource_id) for day in days] == [
            ("knowledge_base", kept.id)
        ]

    async def test_the_usage_card_counts_syncs_search_days_cost_and_agents(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        source = await _source(tenant, base)
        await _sync(tenant, source, days_ago=1, spent="0.50")
        await _sync(tenant, source, days_ago=2, by_hand=True, spent="0.25")
        await _sync(tenant, source, days_ago=45, spent="4.00")
        await _search_days(tenant, base, 1, 30, 70)
        await _bind(tenant, base)

        usage = await HousekeepingService(db).usage(tenant.owner, "knowledge_base", base.id)

        assert usage.syncs_30d == 2
        assert usage.read_days_60d == 2
        assert usage.cost_30d_usd == Decimal("0.75")
        assert usage.fires_30d is None
        assert [dependant.resource_type for dependant in usage.dependants] == ["agent"]
        assert usage.hidden_dependants == 0

    async def test_the_usage_card_leaves_the_cost_unknown_without_linked_spend(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        await _sync(tenant, await _source(tenant, base), days_ago=1)

        usage = await HousekeepingService(db).usage(tenant.owner, "knowledge_base", base.id)

        assert usage.syncs_30d == 1
        assert usage.cost_30d_usd is None


class TestSearchesRecorded:
    async def test_a_recorded_search_only_moves_the_last_use_forward(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        base = await _base(tenant)
        member = await tenant.person("member")

        async def touch(at: datetime, user_id: uuid.UUID) -> None:
            await resource_last_use_repo.touch(
                db,
                organization_id=tenant.org.id,
                resource_type="knowledge_base",
                resource_ids=[base.id, base.id],
                user_id=user_id,
                at=at,
            )

        await touch(_days_ago(1), tenant.owner.user_id)
        await touch(_days_ago(3), member.user_id)
        use = await db.scalar(
            select(ResourceLastUse)
            .where(ResourceLastUse.resource_id == base.id)
            .execution_options(populate_existing=True)
        )
        assert use is not None
        assert (use.last_used_at, use.last_used_by_user_id) == (_days_ago(1), tenant.owner.user_id)

        await touch(NOW, member.user_id)
        await db.refresh(use)
        assert (use.last_used_at, use.last_used_by_user_id) == (NOW, member.user_id)

    async def test_only_the_organizations_own_bases_are_recorded(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        own = await _base(tenant)
        other = await Tenant(db).setup()
        elsewhere = await _base(other)

        await UsageService(db).record_searches(
            tenant.org.id, [own, elsewhere], user_id=tenant.owner.user_id
        )
        await UsageService(db).record_searches(tenant.org.id, [], user_id=None)

        uses = (await db.scalars(select(ResourceLastUse))).all()
        assert [(use.organization_id, use.resource_id) for use in uses] == [(tenant.org.id, own.id)]
