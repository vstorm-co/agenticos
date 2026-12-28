"""Removing a long-inactive member from their Housekeeping review, against a real database.

What a mock cannot show: that removal is offered only past its own threshold and only
for a member the caller may remove here, that every refusal is checked again when the
request arrives, that removal runs through the members page's own checks and revokes
what it revokes, and that History records it against the review.
"""

import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.artifact import Artifact
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.conversation import Conversation
from app.db.models.conversation_member import ConversationMember
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import GrantLevel, ResourceGrant
from app.db.models.user import User
from app.repositories import member_repo
from app.schemas.housekeeping import HousekeepingSettingsUpdate
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago
from tests.integration.test_housekeeping_member_estate import (
    _estate,
    _gone_quiet,
    _key,
    _membership_id,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _allow_removal(db: AsyncSession, tenant: Tenant, *, days: int = 60) -> None:
    await HousekeepingService(db).update_settings(
        tenant.owner,
        HousekeepingSettingsUpdate.model_validate(
            {"member_removal": {"enabled": True, "days": days}}
        ),
    )


async def _set(db: AsyncSession, person: AuthContext, **values: object) -> None:
    await db.execute(
        update(OrganizationMember)
        .where(
            OrganizationMember.organization_id == person.organization_id,
            OrganizationMember.user_id == person.user_id,
        )
        .values(**values)
    )


async def _remove(
    db: AsyncSession, tenant: Tenant, person: AuthContext, *, caller: AuthContext | None = None
) -> None:
    await HousekeepingService(db).remove_member(
        caller or tenant.owner, await _membership_id(db, person)
    )


class TestWhenItIsOffered:
    async def test_it_is_not_offered_while_the_setting_is_off(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)

        estate = await _estate(db, tenant, member)

        assert estate.removal is None
        with pytest.raises(BadRequestError, match="switched off"):
            await _remove(db, tenant, member)

    async def test_past_its_threshold_it_lists_every_step_removal_takes(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        await _key(tenant, member)
        await _key(tenant, member, revoked_at=_days_ago(3))
        agent = await tenant.agent(owner=member)
        await tenant.routine(agent, creator=member, is_active=True)
        await _allow_removal(db, tenant)

        estate = await _estate(db, tenant, member)

        assert estate.removal is not None
        assert (estate.removal.days_inactive, estate.removal.threshold_days) == (90, 60)
        assert estate.removal.owned == len(estate.items) + estate.personal
        assert [(step.what, step.count) for step in estate.removal.revokes] == [
            ("groups", 0),
            ("shares", 0),
            ("rooms", 0),
            ("connected_apps", 0),
            ("api_keys", 1),
            ("coding_workspaces", 0),
            ("coding_accounts", 0),
            ("account_connections", 0),
            ("routines", 1),
            ("phone_contact", 0),
            ("subscription_sign_ins", None),
            ("page_edit_consents", 0),
        ]

    async def test_shares_and_rooms_count_this_member_in_this_organization_alone(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        colleague = await tenant.person("member")
        agent = await tenant.agent()
        rooms = [
            Conversation(
                organization_id=tenant.org.id, kind="room", title=title, visibility="private"
            )
            for title in ("Launch", "Support")
        ]
        db.add_all(rooms)
        await db.flush()
        db.add_all(
            ConversationMember(
                organization_id=tenant.org.id, conversation_id=room.id, user_id=person.user_id
            )
            for room, person in [(rooms[0], member), (rooms[1], member), (rooms[0], colleague)]
        )
        db.add_all(
            ResourceGrant(
                organization_id=tenant.org.id,
                subject_user_id=person.user_id,
                resource_type="agent",
                resource_id=agent.id,
                level=GrantLevel.EDIT.value,
            )
            for person in (member, colleague)
        )
        await db.flush()
        await _allow_removal(db, tenant)

        estate = await _estate(db, tenant, member)

        assert estate.removal is not None
        counts = {step.what: step.count for step in estate.removal.revokes}
        assert (counts["shares"], counts["rooms"]) == (1, 2)

    async def test_pages_are_counted_once_however_many_editors_they_have(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        editors = [await tenant.person("builder"), await tenant.person("builder")]
        pages = [
            Artifact(
                organization_id=tenant.org.id,
                owner_user_id=member.user_id,
                name=f"page-{index}",
                title="Report",
            )
            for index in range(2)
        ]
        db.add_all(pages)
        await db.flush()
        db.add_all(
            ResourceGrant(
                organization_id=tenant.org.id,
                subject_user_id=editor.user_id,
                resource_type="artifact",
                resource_id=page.id,
                level=GrantLevel.EDIT_DATA.value,
            )
            for page, editor in [
                (pages[0], editors[0]),
                (pages[0], editors[1]),
                (pages[1], editors[0]),
            ]
        )
        await db.flush()
        await _allow_removal(db, tenant)

        estate = await _estate(db, tenant, member)

        assert estate.removal is not None
        assert {step.what: step.count for step in estate.removal.revokes}["page_edit_consents"] == 2

    async def test_it_waits_for_its_own_threshold(self, db: AsyncSession, tenant: Tenant) -> None:
        member = await _gone_quiet(db, tenant)
        await _allow_removal(db, tenant, days=120)

        estate = await _estate(db, tenant, member)

        assert estate.removal is None
        with pytest.raises(BadRequestError, match="removal threshold"):
            await _remove(db, tenant, member)

    async def test_it_is_offered_for_a_member_on_a_custom_role_the_caller_outranks(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        admin = await tenant.person("admin")
        member = await _gone_quiet(db, tenant)
        await tenant.give_custom_role(member, agents__view="all", runs__view="all")
        await _allow_removal(db, tenant)

        assert (await _estate(db, tenant, member, caller=admin)).removal is not None

        await _remove(db, tenant, member, caller=admin)
        assert not await member_repo.get(db, organization_id=tenant.org.id, user_id=member.user_id)


class TestRefusals:
    async def test_an_owner_is_never_offered_even_beside_another_owner(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        owner = await _gone_quiet(db, tenant, role="owner")
        await _allow_removal(db, tenant)

        estate = await _estate(db, tenant, owner)

        assert estate.removal is None
        with pytest.raises(BadRequestError, match="Owner"):
            await _remove(db, tenant, owner)

    async def test_the_last_owner_is_never_offered(self, db: AsyncSession, tenant: Tenant) -> None:
        admin = await tenant.person("admin")
        await _set(db, tenant.owner, joined_at=_days_ago(400), last_active_at=_days_ago(90))
        await _allow_removal(db, tenant)

        estate = await _estate(db, tenant, tenant.owner, caller=admin)

        assert estate.removal is None
        with pytest.raises(BadRequestError, match="Owner"):
            await _remove(db, tenant, tenant.owner, caller=admin)
        assert await member_repo.get(
            db, organization_id=tenant.org.id, user_id=tenant.owner.user_id
        )

    @pytest.mark.parametrize("source", ["directory", "discord"])
    async def test_a_member_the_directory_or_discord_keeps_is_not_offered(
        self, db: AsyncSession, tenant: Tenant, source: str
    ) -> None:
        member = await _gone_quiet(db, tenant)
        await _set(db, member, source=source)
        await _allow_removal(db, tenant)

        estate = await _estate(db, tenant, member)

        assert estate.removal is None
        with pytest.raises(BadRequestError, match="directory or Discord"):
            await _remove(db, tenant, member)

    async def test_a_peer_of_the_callers_rank_is_not_offered(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        admin = await tenant.person("admin")
        peer = await _gone_quiet(db, tenant, role="admin")
        await _allow_removal(db, tenant)

        estate = await _estate(db, tenant, peer, caller=admin)

        assert estate.removal is None
        with pytest.raises(BadRequestError, match="does not outrank"):
            await _remove(db, tenant, peer, caller=admin)

    async def test_a_member_who_acted_again_is_not_removed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        await _allow_removal(db, tenant)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        await _set(db, member, last_active_at=_days_ago(1))

        with pytest.raises(BadRequestError, match="acted here again"):
            await _remove(db, tenant, member)
        assert await member_repo.get(db, organization_id=tenant.org.id, user_id=member.user_id)

    async def test_a_key_does_not_remove_a_member(self, db: AsyncSession, tenant: Tenant) -> None:
        member = await _gone_quiet(db, tenant)
        await _allow_removal(db, tenant)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        through_key = AuthContext(
            user_id=tenant.owner.user_id,
            organization_id=tenant.org.id,
            role="owner",
            api_key_id=uuid.uuid4(),
        )

        with pytest.raises(BadRequestError, match="signed in"):
            await _remove(db, tenant, member, caller=through_key)

    async def test_a_caller_without_members_manage_finds_nothing(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        builder = await tenant.person("builder")
        await _allow_removal(db, tenant)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        with pytest.raises(NotFoundError):
            await _remove(db, tenant, member, caller=builder)

    async def test_another_organizations_member_is_not_found(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        await _allow_removal(db, tenant)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        other = await Tenant(db).setup()
        await _allow_removal(db, other)

        with pytest.raises(NotFoundError):
            await _remove(db, tenant, member, caller=other.owner)
        assert await member_repo.get(db, organization_id=tenant.org.id, user_id=member.user_id)


class TestRemoving:
    async def test_removal_revokes_what_it_lists_and_history_records_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        user = await db.get(User, member.user_id)
        assert user is not None
        user.full_name = "Ada Byron"
        key = await _key(tenant, member)
        agent = await tenant.agent(owner=member)
        await _allow_removal(db, tenant)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        membership_id = await _membership_id(db, member)
        name = "Ada Byron"

        await _remove(db, tenant, member)

        assert (
            await member_repo.get(db, organization_id=tenant.org.id, user_id=member.user_id) is None
        )
        await db.refresh(key)
        await db.refresh(agent)
        assert key.revoked_at is not None
        assert agent.owner_user_id == member.user_id
        actions = {
            row.action: row
            for row in (
                await db.scalars(
                    select(AppAdminAuditLog).where(
                        AppAdminAuditLog.organization_id == tenant.org.id,
                        AppAdminAuditLog.action.in_(
                            ["member.removed", "housekeeping.member_removed"]
                        ),
                    )
                )
            ).all()
        }
        assert actions["member.removed"].target_id == str(member.user_id)
        assert actions["housekeeping.member_removed"].target_id == str(membership_id)
        assert actions["housekeeping.member_removed"].details == {
            "finding_id": actions["housekeeping.member_removed"].details["finding_id"],
            "name": name,
        }
        findings = await HousekeepingService(db).findings(tenant.owner, resource_type="member")
        assert membership_id not in {finding.resource_id for finding in findings.items}
        history = await HousekeepingService(db).history(tenant.owner, resource_type="member")
        removed = [item for item in history.items if item.kind == "member_removed"]
        assert [(item.resource_id, item.resource_name) for item in removed] == [
            (membership_id, name)
        ]

    async def test_a_member_with_no_name_is_not_recorded_by_their_email(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await _gone_quiet(db, tenant)
        user = await db.get(User, member.user_id)
        assert user is not None
        user.full_name = None
        await _allow_removal(db, tenant)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        await _remove(db, tenant, member)

        [entry] = (
            await db.scalars(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.organization_id == tenant.org.id,
                    AppAdminAuditLog.action == "housekeeping.member_removed",
                )
            )
        ).all()
        assert set(entry.details or {}) == {"finding_id"}
        assert user.email not in str(entry.details)


class TestTheThreshold:
    async def test_it_is_off_by_default_at_ninety_days(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        settings = await HousekeepingService(db).settings(tenant.owner)

        assert (settings.member_removal.enabled, settings.member_removal.days) == (False, 90)

    async def test_it_may_not_be_shorter_than_the_review(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        service = HousekeepingService(db)

        with pytest.raises(BadRequestError) as shorter:
            await service.update_settings(
                tenant.owner,
                HousekeepingSettingsUpdate.model_validate(
                    {
                        "member_removal": {"enabled": True, "days": 30},
                        "member_inactive": {"days": 45},
                    }
                ),
            )
        await _allow_removal(db, tenant, days=60)
        with pytest.raises(BadRequestError) as longer_review:
            await service.update_settings(
                tenant.owner,
                HousekeepingSettingsUpdate.model_validate({"member_inactive": {"days": 90}}),
            )

        assert shorter.value.details["fields"][0]["field"] == "member_removal.days"
        assert longer_review.value.details["fields"][0]["field"] == "member_inactive.days"

    async def test_a_switched_off_removal_keeps_its_days_whatever_the_review(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        settings = await HousekeepingService(db).update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate(
                {"member_removal": {"days": 30}, "member_inactive": {"days": 45}}
            ),
        )

        assert (settings.member_removal.days, settings.member_inactive.days) == (30, 45)
