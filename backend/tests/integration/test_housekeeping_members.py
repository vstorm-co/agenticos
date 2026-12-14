"""Members who stopped acting in the organization, against a real database.

What a mock cannot show: that the threshold compares against the stored last
activity and join time, that only people who manage members see the suggestion and
never the member it is about, that a member who comes back drops out at once, and
that one organization's members never surface in another's.
"""

import uuid
from datetime import timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.db.models.organization import OrganizationMember
from app.db.models.user import User
from app.repositories import member_repo
from app.schemas.housekeeping import HousekeepingKeepCreate, HousekeepingSettingsUpdate
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago, _open

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _membership(db: AsyncSession, person: AuthContext) -> OrganizationMember:
    membership = await member_repo.get(
        db, organization_id=person.organization_id, user_id=person.user_id
    )
    assert membership is not None
    return membership


async def _seen(
    db: AsyncSession, person: AuthContext, *, active_days: int | None, joined_days: int = 400
) -> OrganizationMember:
    """Date the person's membership: joined and last active this many days before NOW."""
    membership = await _membership(db, person)
    await db.execute(
        update(OrganizationMember)
        .where(OrganizationMember.id == membership.id)
        .values(
            joined_at=_days_ago(joined_days),
            last_active_at=None if active_days is None else _days_ago(active_days),
        )
    )
    await db.refresh(membership)
    return membership


class TestTheRule:
    async def test_a_member_inactive_past_30_days_is_offered_for_review(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        early = await _seen(db, await tenant.person("member"), active_days=29)
        due = await _seen(db, await tenant.person("member"), active_days=30)
        late = await _seen(db, await tenant.person("builder"), active_days=31)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        found = await _open(db, tenant.org)
        assert ("member", due.id, "member_inactive") in found
        assert ("member", late.id, "member_inactive") in found
        assert ("member", early.id, "member_inactive") not in found
        listed = await HousekeepingService(db).findings(tenant.owner, resource_type="member")
        days = {item.resource_id: (item.reason_key, item.params["days"]) for item in listed.items}
        assert days[late.id] == ("member_inactive", 31)

    async def test_a_member_never_stamped_is_judged_from_when_they_joined(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        newcomer = await _seen(db, await tenant.person("member"), active_days=None, joined_days=10)
        settled = await _seen(db, await tenant.person("member"), active_days=None, joined_days=40)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        found = {resource_id for _, resource_id, _ in await _open(db, tenant.org)}
        assert settled.id in found
        assert newcomer.id not in found

    async def test_somebody_who_joined_within_the_threshold_is_not_judged_yet(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        recent = await _seen(db, await tenant.person("member"), active_days=29, joined_days=29)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert ("member", recent.id, "member_inactive") not in await _open(db, tenant.org)

    async def test_the_threshold_and_the_switch_are_the_organizations(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _seen(db, await tenant.person("member"), active_days=50)
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate({"member_inactive": {"days": 60}}),
        )
        await service.compute(tenant.org.id, now=NOW)
        assert await _open(db, tenant.org) == set()

        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate({"member_inactive": {"days": 45}}),
        )
        await service.compute(tenant.org.id, now=NOW)
        assert ("member", member.id, "member_inactive") in await _open(db, tenant.org)

        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate({"member_inactive": {"enabled": False}}),
        )
        await service.compute(tenant.org.id, now=NOW)
        assert await _open(db, tenant.org) == set()

    @pytest.mark.parametrize("days", [13, 366])
    def test_a_threshold_outside_its_bounds_is_refused(self, days: int) -> None:
        with pytest.raises(ValidationError):
            HousekeepingSettingsUpdate.model_validate({"member_inactive": {"days": days}})

    async def test_a_kept_member_is_not_offered(self, db: AsyncSession, tenant: Tenant) -> None:
        member = await _seen(db, await tenant.person("member"), active_days=90)

        await HousekeepingService(db).record_keep(
            tenant.owner,
            HousekeepingKeepCreate(
                resource_type="member", resource_id=member.id, reason="seasonal", duration="3m"
            ),
        )
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()


class TestWhoSeesIt:
    async def test_people_who_manage_members_see_it_and_others_do_not(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        admin = await tenant.person("admin")
        builder = await tenant.person("builder")
        viewer = await tenant.person("viewer")
        member = await _seen(db, await tenant.person("member"), active_days=90)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        for manager in (tenant.owner, admin):
            listed = await HousekeepingService(db).findings(manager, resource_type="member")
            assert [item.resource_id for item in listed.items] == [member.id]
        for other in (builder, viewer):
            assert (await HousekeepingService(db).findings(other)).items == []
            assert (await HousekeepingService(db).summary(other)).items == []

    async def test_the_member_never_sees_the_suggestion_about_themselves(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        admin = await tenant.person("admin")
        own = await _seen(db, admin, active_days=90)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert ("member", own.id, "member_inactive") in await _open(db, tenant.org)
        assert (await HousekeepingService(db).findings(admin)).items == []

    async def test_a_member_who_cannot_review_cannot_keep_one(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        builder = await tenant.person("builder")
        member = await _seen(db, await tenant.person("member"), active_days=90)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        with pytest.raises(NotFoundError):
            await HousekeepingService(db).record_keep(
                builder,
                HousekeepingKeepCreate(
                    resource_type="member", resource_id=member.id, reason="other", duration="3m"
                ),
            )

    async def test_another_organizations_members_never_surface(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        stranger = await _seen(db, await other.person("member"), active_days=90)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        await HousekeepingService(db).compute(other.org.id, now=NOW)

        assert await _open(db, tenant.org) == set()
        assert (await HousekeepingService(db).findings(tenant.owner)).items == []
        with pytest.raises(NotFoundError):
            await HousekeepingService(db).record_keep(
                tenant.owner,
                HousekeepingKeepCreate(
                    resource_type="member", resource_id=stranger.id, reason="other", duration="3m"
                ),
            )


class TestComingBack:
    async def test_acting_again_drops_the_suggestion_at_once_and_closes_it_next_pass(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        person = await tenant.person("member")
        member = await _seen(db, person, active_days=90)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        await member_repo.stamp_active(
            db,
            organization_id=tenant.org.id,
            user_id=person.user_id,
            at=NOW,
            stale_before=NOW - timedelta(hours=1),
        )

        assert (await HousekeepingService(db).findings(tenant.owner)).items == []
        result = await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        assert result.closed == 1
        assert ("member", member.id, "member_inactive") not in await _open(db, tenant.org)

    async def test_a_removed_member_drops_out(self, db: AsyncSession, tenant: Tenant) -> None:
        person = await tenant.person("member")
        await _seen(db, person, active_days=90)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        membership = await _membership(db, person)
        await db.delete(membership)
        await db.flush()

        assert (await HousekeepingService(db).findings(tenant.owner)).items == []
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        assert await _open(db, tenant.org) == set()

    async def test_the_finding_names_the_person(self, db: AsyncSession, tenant: Tenant) -> None:
        person = await tenant.person("member")
        await _seen(db, person, active_days=90)
        user = await db.get(User, person.user_id)
        assert user is not None
        user.full_name = f"Ada {uuid.uuid4().hex[:4]}"
        await db.flush()
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        [item] = (await HousekeepingService(db).findings(tenant.owner)).items

        assert item.resource_name == user.full_name
        assert item.owner is not None and item.owner.user_id == person.user_id
