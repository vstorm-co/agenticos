"""The weekly housekeeping digest against a real database.

What a mock cannot show: that a member is due on their own Monday morning and
once a week however often the job runs, that each reader is told only what they
may act on - their own personal suggestions included, amounts only where they
may see spending, snoozes left out - that the organization's part reaches its
owners and admins alone, and that preferences, organizations and tenants keep
apart.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext
from app.db.models.agent import Agent, AgentStatus
from app.db.models.housekeeping import HousekeepingFinding, HousekeepingKeep
from app.db.models.notification import Notification
from app.db.models.notification_delivery import NotificationDelivery
from app.db.models.organization import OrganizationMember
from app.db.models.user import User
from app.db.models.watch import Watch
from app.repositories import notification_repo
from app.schemas.housekeeping import HousekeepingDigest
from app.services.email.templates import render_email
from app.services.housekeeping import Digest, HousekeepingService, organizations_due
from app.services.notification_center import NotificationCenterService
from app.services.notifications import NotificationService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago
from tests.integration.test_housekeeping_access import _secret

pytestmark = pytest.mark.anyio

MONDAY = datetime.combine(
    NOW.date() + timedelta(days=(7 - NOW.weekday()) % 7), datetime.min.time(), tzinfo=UTC
).replace(hour=8)
"""08:00 UTC on the first Monday from today, so a snooze made now still holds then."""


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _finding(
    tenant: Tenant,
    resource_type: str,
    resource_id: uuid.UUID,
    *,
    rule: str = "agent_not_called",
    reason: str = "not_called",
    params: dict[str, int] | None = None,
    saving: str | None = None,
    owner: AuthContext | None = None,
    seen_days: int = 10,
) -> HousekeepingFinding:
    finding = HousekeepingFinding(
        organization_id=tenant.org.id,
        resource_type=resource_type,
        resource_id=resource_id,
        rule=rule,
        reason_key=reason,
        params=params or {"days": 40},
        estimated_monthly_usd=None if saving is None else Decimal(saving),
        owner_user_id=None if owner is None else owner.user_id,
        evidence_as_of=NOW,
        first_seen_at=_days_ago(seen_days),
        computed_at=NOW,
    )
    tenant.db.add(finding)
    await tenant.db.flush()
    return finding


async def _unused(
    tenant: Tenant,
    *,
    owner: AuthContext | None = None,
    saving: str | None = None,
    seen_days: int = 10,
) -> Agent:
    agent = await tenant.agent(owner=owner, status=AgentStatus.PUBLISHED, published=True)
    await _finding(tenant, "agent", agent.id, saving=saving, seen_days=seen_days)
    return agent


async def _zone(db: AsyncSession, person: AuthContext, zone: str | None) -> None:
    await db.execute(update(User).where(User.id == person.user_id).values(time_zone=zone))


async def _locale(db: AsyncSession, person: AuthContext, locale: str | None) -> None:
    await db.execute(update(User).where(User.id == person.user_id).values(locale=locale))


async def _send(tenant: Tenant, at: datetime = MONDAY) -> int:
    return await Digest(tenant.db, tenant.org.id, now=at).send()


async def _digests(db: AsyncSession, person: AuthContext) -> list[Notification]:
    rows = await db.scalars(
        select(Notification)
        .where(
            Notification.event_type == "housekeeping_digest",
            Notification.recipient_user_id == person.user_id,
        )
        .order_by(Notification.created_at)
    )
    return list(rows.all())


async def _context(db: AsyncSession, person: AuthContext) -> dict[str, object]:
    [row] = await _digests(db, person)
    return row.render_context or {}


class TestWhen:
    async def test_each_member_is_due_on_their_own_monday_morning(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        await _zone(db, member, "America/New_York")
        await _unused(tenant, owner=member)

        assert await _send(tenant, MONDAY - timedelta(minutes=1)) == 0
        assert await _send(tenant) == 1
        assert len(await _digests(db, tenant.owner)) == 1
        assert await _digests(db, member) == []

        assert await _send(tenant, MONDAY + timedelta(hours=4, minutes=59)) == 0
        assert await _send(tenant, MONDAY + timedelta(hours=5)) == 1
        [row] = await _digests(db, member)
        year, week, _ = MONDAY.isocalendar()
        assert row.occurrence_id == f"{tenant.org.id}:{year}-W{week:02d}"

    @pytest.mark.parametrize("days", [-1, 1, 2])
    async def test_nobody_is_due_on_another_day(
        self, db: AsyncSession, tenant: Tenant, days: int
    ) -> None:
        await _unused(tenant)

        assert await _send(tenant, MONDAY + timedelta(days=days, hours=2)) == 0
        assert await _digests(db, tenant.owner) == []

    async def test_an_unknown_time_zone_is_read_as_utc(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _zone(db, tenant.owner, "Mars/Olympus_Mons")
        await _unused(tenant)

        assert await _send(tenant) == 1

    async def test_a_later_tick_or_a_retried_job_in_the_same_week_sends_nothing_twice(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _unused(tenant)

        assert await _send(tenant) == 1
        assert await _send(tenant) == 0
        assert await _send(tenant, MONDAY + timedelta(hours=9)) == 0
        [row] = await _digests(db, tenant.owner)
        again = HousekeepingDigest.model_validate(
            {
                "locale": "en",
                "organization_name": "Acme",
                "as_of": MONDAY,
                "path": "/housekeeping",
                "count": 1,
                "estimated_monthly_usd": None,
                "items": [],
                "types": [],
                "organization": None,
            }
        )
        assert not await NotificationService(db).housekeeping_digest(
            again,
            organization_id=tenant.org.id,
            recipient_id=tenant.owner.user_id,
            occurrence_id=row.occurrence_id,
        )
        assert len(await _digests(db, tenant.owner)) == 1

        assert await _send(tenant, MONDAY + timedelta(days=7)) == 1
        assert len(await _digests(db, tenant.owner)) == 2


class TestWhatAMemberIsTold:
    async def test_nothing_to_review_sends_nothing(self, db: AsyncSession, tenant: Tenant) -> None:
        member = await tenant.person("member")
        await _unused(tenant, owner=member)
        await db.execute(update(HousekeepingFinding).values(closed_at=NOW))

        assert await _send(tenant) == 0

    async def test_the_reader_is_told_how_many_and_the_five_worth_most_first(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agents = [await _unused(tenant, saving=f"{n}.00", seen_days=n) for n in range(1, 8)]
        await _finding(
            tenant,
            "agent",
            agents[0].id,
            rule="agent_expensive_model",
            reason="expensive_model",
            params={"runs": 3},
            saving="9.00",
        )

        await _send(tenant)

        context = await _context(db, tenant.owner)
        assert context["wording"] == "housekeeping_digest"
        assert context["count"] == 7
        assert context["saving"] == "36.00"
        assert context["personal_phrase"] == "7 things"
        items = context["items"]
        assert isinstance(items, list)
        assert [item["name"] for item in items] == [
            agents[0].name,
            *(agent.name for agent in reversed(agents[3:])),
        ]
        assert items[0]["reason"] == "Costly model, 3 runs in 30 days"
        assert items[1]["reason"] == "Not called in 40 days"
        assert items[0]["item_saving"] == "$9.00"
        types = context["types"]
        assert isinstance(types, list)
        assert [(kind["label"], kind["count"]) for kind in types] == [("Agents 7", 7)]
        [row] = await _digests(db, tenant.owner)
        assert row.summary == "Housekeeping: 7 things to review in Acme"

    async def test_a_total_in_another_currency_is_the_sum_of_the_converted_amounts_printed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        tenant.org.reporting_quote = {"currency": "EUR", "units_per_usd": "0.92"}
        for _ in range(3):
            await _unused(tenant, saving="10.104")
        await db.flush()

        await _send(tenant)

        context = await _context(db, tenant.owner)
        items = context["items"]
        assert isinstance(items, list)
        assert [item["item_saving"] for item in items] == ["EUR 9.30"] * 3
        assert context["saving_reported"] == "27.90"
        assert "EUR 27.90" in str(context["t_intro"])

    async def test_links_name_the_organization(self, db: AsyncSession, tenant: Tenant) -> None:
        await _unused(tenant)

        await _send(tenant)

        context = await _context(db, tenant.owner)
        [row] = await _digests(db, tenant.owner)
        types = context["types"]
        assert isinstance(types, list)
        assert types[0]["url"].endswith(f"/agents?show=review&org={tenant.org.id}")
        items = context["items"]
        assert isinstance(items, list)
        agent_id = items[0]["resource_id"]
        assert items[0]["url"].endswith(f"/housekeeping?item=agent:{agent_id}&org={tenant.org.id}")
        assert str(context["dashboard_url"]).endswith(f"/housekeeping?org={tenant.org.id}")
        assert row.context_url == f"/housekeeping?org={tenant.org.id}"
        _, html, text = render_email("housekeeping_digest", context)
        assert f"/agents?show=review&amp;org={tenant.org.id}" in html
        assert f"/agents?show=review&org={tenant.org.id}" in text
        assert f'item=agent:{agent_id}&amp;org={tenant.org.id}">{items[0]["name"]}</a>' in html

    async def test_a_reader_who_cannot_open_the_organization_tab_lands_on_their_list(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        viewer = await tenant.person("viewer")
        watch = await tenant.watch(viewer, is_active=True)
        await _finding(
            tenant, "watch", watch.id, rule="watch_unread", reason="output_unread", owner=viewer
        )

        await _send(tenant)

        [row] = await _digests(db, viewer)
        assert row.context_url == f"/routines?show=review&org={tenant.org.id}"

    async def test_it_counts_what_the_readers_card_counts_and_says_when(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        await _zone(db, tenant.owner, "Europe/Warsaw")
        for saving in ("4.00", "6.50", None):
            await _unused(tenant, saving=saving)
        mine = await _unused(tenant, owner=member, saving="2.00")
        await _finding(
            tenant,
            "agent",
            mine.id,
            rule="agent_expensive_model",
            reason="expensive_model",
            saving="5.00",
        )

        await _send(tenant)

        for person in (tenant.owner, member):
            card = await HousekeepingService(db).summary(person)
            context = await _context(db, person)
            assert context["count"] == sum(item.count for item in card.items)
            amounts = [item.estimated_monthly_usd or Decimal(0) for item in card.items]
            if card.money_visible:
                assert Decimal(str(context["saving"])) == sum(amounts)
            else:
                assert "saving" not in context
        owner = await _context(db, tenant.owner)
        assert owner["as_of"] == MONDAY.astimezone(ZoneInfo("Europe/Warsaw")).isoformat()
        local_day = MONDAY.astimezone(ZoneInfo("Europe/Warsaw")).date().isoformat()
        assert str(owner["t_intro"]).endswith(
            f"Counted on {local_day}; the console shows what has changed since."
        )

    async def test_each_reader_is_written_to_in_their_own_language(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        await _locale(db, member, "pl")
        await _locale(db, tenant.owner, "xx")
        await _unused(tenant, owner=member)
        await _unused(tenant)

        await _send(tenant)

        mine = await _context(db, member)
        assert mine["lang"] == "pl"
        items = mine["items"]
        assert isinstance(items, list)
        assert items[0]["reason"] == "Bez wywołania od 40 dni"
        subject, html, text = render_email("housekeeping_digest", mine)
        assert subject == "Acme - co możesz uporządkować w tym tygodniu"
        assert '<html lang="pl"' in html
        assert "Masz 1 rzecz do przejrzenia w Acme." in text
        assert "Agenci 1" in text
        assert "[[" not in html + text
        owners = await _context(db, tenant.owner)
        assert owners["lang"] == "en"
        org_types = owners["org_types"]
        assert isinstance(org_types, list)
        assert [kind["label"] for kind in org_types] == ["Agents 2"]
        _, html, text = render_email("housekeeping_digest", owners)
        assert "You have 2 things to review in Acme." in text
        assert "[[" not in html + text

    async def test_without_access_to_spending_no_amount_is_given(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        await _unused(tenant, owner=member, saving="4.50")

        await _send(tenant)

        context = await _context(db, member)
        assert "saving" not in context
        items = context["items"]
        assert isinstance(items, list)
        assert items[0]["item_saving"] == ""
        _, html, text = render_email("housekeeping_digest", context)
        assert "4.5" not in html
        assert "4.5" not in text

    @pytest.mark.security
    async def test_a_custom_role_is_told_what_its_own_permissions_reach(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        reader = await tenant.person("viewer")
        await tenant.give_custom_role(
            reader, agents__view="all", agents__edit="all", runs__view="all"
        )
        bystander = await tenant.person("viewer")
        await tenant.give_custom_role(bystander, agents__view="all")
        await _unused(tenant, saving="4.00")

        await _send(tenant)

        [row] = await _digests(db, reader)
        assert row.context_url == f"/housekeeping?org={tenant.org.id}"
        context = await _context(db, reader)
        assert (context["count"], context["organization"]) == (1, False)
        assert "$4.00" in str(context["t_intro"])
        assert await _digests(db, bystander) == []

    async def test_a_viewer_is_told_of_their_own_watch_and_an_admin_is_not(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        viewer = await tenant.person("viewer")
        watch = await tenant.watch(viewer, is_active=True)
        await _finding(
            tenant, "watch", watch.id, rule="watch_unread", reason="output_unread", owner=viewer
        )

        await _send(tenant)

        mine = await _context(db, viewer)
        items = mine["items"]
        assert isinstance(items, list)
        assert [(item["name"], item["reason"]) for item in items] == [
            ("Reviews", "Nobody reads the output")
        ]
        assert mine["organization"] is False
        assert await _digests(db, tenant.owner) == []

    async def test_a_snoozed_suggestion_is_left_out(self, db: AsyncSession, tenant: Tenant) -> None:
        member = await tenant.person("member")
        agent = await _unused(tenant, owner=member)
        service = HousekeepingService(db)
        [finding] = (await service.findings(member)).items
        await service.snooze(member, finding.id, "1w")
        await service.snooze(tenant.owner, finding.id, "1w")

        assert await _send(tenant) == 1

        assert await _digests(db, member) == []
        context = await _context(db, tenant.owner)
        assert context["wording"] == "housekeeping_digest_org"
        assert context["count"] == 1
        assert context["personal_phrase"] == ""
        [row] = await _digests(db, tenant.owner)
        assert row.summary == "Housekeeping: 1 thing to look at across Acme"
        assert agent.name not in render_email("housekeeping_digest", context)[2]


class TestTheOrganizationsPart:
    async def test_it_reaches_owners_and_admins_only(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        admin = await tenant.person("admin")
        member = await tenant.person("member")
        await _unused(tenant, owner=member, saving="2.00")
        await _unused(tenant, owner=admin, saving="3.00")

        assert await _send(tenant) == 3

        for person in (tenant.owner, admin):
            context = await _context(db, person)
            assert context["organization"] is True
            assert context["org_count"] == 2
            assert context["t_org_line"] == (
                "2 things to review across the organization, worth about $5.00 a month."
            )
        assert (await _context(db, member))["organization"] is False

    async def test_a_members_personal_resources_are_not_counted(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        await _unused(tenant, saving="2.00")
        secret = await _secret(tenant, owner=member, visibility="private")
        await _finding(
            tenant,
            "secret",
            secret.id,
            rule="secret_unreferenced",
            reason="unreferenced",
            owner=member,
        )

        await _send(tenant)

        assert (await _context(db, member))["count"] == 1
        context = await _context(db, tenant.owner)
        assert context["org_count"] == 1
        org_types = context["org_types"]
        assert isinstance(org_types, list)
        assert [(kind["label"], kind["count"]) for kind in org_types] == [("Agents 1", 1)]

    async def test_keeps_ending_within_a_week_are_counted_and_later_ones_are_not(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        for days in (7, 8):
            db.add(
                HousekeepingKeep(
                    organization_id=tenant.org.id,
                    resource_type="agent",
                    resource_id=uuid.uuid4(),
                    reason="seasonal",
                    expires_at=MONDAY + timedelta(days=days),
                )
            )
        db.add(
            HousekeepingKeep(
                organization_id=tenant.org.id,
                resource_type="agent",
                resource_id=uuid.uuid4(),
                reason="seasonal",
                expires_at=None,
            )
        )
        await db.flush()

        assert await _send(tenant) == 1

        context = await _context(db, tenant.owner)
        assert context["wording"] == "housekeeping_digest_org"
        assert context["keeps_expiring"] == 1
        assert context["org_count"] == 0
        assert context["count"] == 1
        assert await _digests(db, member) == []
        _, _, text = render_email("housekeeping_digest", context)
        assert "Keeps ending in the next 7 days: 1" in text
        assert "to review across the organization" not in text

    async def test_a_deleted_resource_is_not_counted(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        viewer = await tenant.person("viewer")
        watch = await tenant.watch(viewer, is_active=True)
        await _finding(
            tenant, "watch", watch.id, rule="watch_unread", reason="output_unread", owner=viewer
        )
        await _finding(
            tenant, "secret", uuid.uuid4(), rule="secret_unreferenced", reason="unreferenced"
        )
        await db.execute(delete(Watch).where(Watch.id == watch.id))

        assert await _send(tenant) == 0

    async def test_an_organization_with_nothing_to_review_tells_its_admins_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await tenant.person("admin")

        assert await _send(tenant) == 0


def _as(person: AuthContext, role: str) -> AuthContext:
    return AuthContext(user_id=person.user_id, organization_id=person.organization_id, role=role)


class TestReadAgain:
    """The inbox and a delayed email recheck the reader's standing, not the sender's."""

    async def test_an_admin_demoted_since_no_longer_reads_the_organizations_part(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        admin = await tenant.person("admin")
        await _unused(tenant, owner=admin)
        await _send(tenant)
        [row] = await _digests(db, admin)
        center = NotificationCenterService(db)

        assert (await center.gate_for(admin, row)).visible is True
        assert (await center.gate_for(_as(admin, "member"), row)).visible is False

    async def test_amounts_need_access_to_spending_when_read(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        builder = await tenant.person("builder")
        await _unused(tenant, owner=builder, saving="4.50")
        await _send(tenant)
        [row] = await _digests(db, builder)
        assert (row.render_context or {})["amounts"] is True
        center = NotificationCenterService(db)

        assert (await center.gate_for(builder, row)).visible is True
        assert (await center.gate_for(_as(builder, "member"), row)).visible is False

    async def test_a_named_resource_the_reader_may_no_longer_act_on_hides_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await _unused(tenant, owner=member)
        await _send(tenant)
        [row] = await _digests(db, member)
        center = NotificationCenterService(db)
        assert (await center.gate_for(member, row)).visible is True

        agent.owner_user_id = tenant.owner.user_id
        agent.visibility = "private"
        await db.flush()

        assert (await center.gate_for(member, row)).visible is False

    async def test_a_named_resource_deleted_since_does_not_hide_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await _unused(tenant, owner=member)
        await _send(tenant)
        [row] = await _digests(db, member)
        await db.execute(delete(Agent).where(Agent.id == agent.id))

        assert (await NotificationCenterService(db).gate_for(member, row)).visible is True

    @pytest.mark.parametrize(
        "item",
        [
            "not an item",
            {"resource_type": "nothing", "resource_id": str(uuid.uuid4())},
            {"resource_type": "agent", "resource_id": "not-an-id"},
        ],
    )
    async def test_a_malformed_item_hides_it(
        self, db: AsyncSession, tenant: Tenant, item: object
    ) -> None:
        member = await tenant.person("member")
        await _unused(tenant, owner=member)
        await _send(tenant)
        [row] = await _digests(db, member)
        row.render_context = {**(row.render_context or {}), "items": [item]}

        assert (await NotificationCenterService(db).gate_for(member, row)).visible is False


class TestPreferencesAndTenants:
    async def test_each_channel_follows_its_own_preference(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        await _unused(tenant)
        await _unused(tenant, owner=member)
        await notification_repo.upsert_channel_preference(
            db,
            user_id=tenant.owner.user_id,
            event_type="housekeeping_digest",
            channel="in_app",
            enabled=False,
        )
        await notification_repo.upsert_channel_preference(
            db,
            user_id=member.user_id,
            event_type="housekeeping_digest",
            channel="email",
            enabled=False,
        )

        await _send(tenant)

        [hidden] = await _digests(db, tenant.owner)
        [shown] = await _digests(db, member)
        assert hidden.in_app_visible is False
        assert shown.in_app_visible is True
        assert await _channels(db, hidden) == {"email"}
        assert await _channels(db, shown) == set()

    async def test_a_person_in_two_organizations_gets_one_digest_from_each(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        db.add(
            OrganizationMember(
                organization_id=other.org.id, user_id=tenant.owner.user_id, role="admin"
            )
        )
        await db.flush()
        mine = await _unused(tenant)
        theirs = await _unused(other)

        assert await _send(tenant) == 1
        assert await _send(other) == 2

        rows = await _digests(db, tenant.owner)
        assert {row.organization_id for row in rows} == {tenant.org.id, other.org.id}
        by_org = {row.organization_id: row.render_context or {} for row in rows}
        assert [item["name"] for item in by_org[tenant.org.id]["items"]] == [mine.name]
        assert [item["name"] for item in by_org[other.org.id]["items"]] == [theirs.name]
        assert by_org[tenant.org.id]["org_count"] == 1
        assert by_org[other.org.id]["org_count"] == 1

    async def test_another_organizations_suggestions_never_appear(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        await _unused(other)

        assert await _send(tenant) == 0
        assert await _digests(db, tenant.owner) == []


async def _channels(db: AsyncSession, row: Notification) -> set[str]:
    rows = await db.scalars(
        select(NotificationDelivery.channel).where(NotificationDelivery.notification_id == row.id)
    )
    return set(rows.all())


async def test_the_schedule_plans_only_organizations_with_somebody_still_due(
    db: AsyncSession, tenant: Tenant
) -> None:
    other = await Tenant(db).setup()
    await _zone(db, other.owner, "Pacific/Honolulu")
    await _unused(tenant)

    assert set(await organizations_due(db, now=MONDAY)) == {tenant.org.id}

    await _send(tenant)

    assert await organizations_due(db, now=MONDAY) == []
