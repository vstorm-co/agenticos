"""What the Housekeeping page draws each resource with, and who it says owns it."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext
from app.db.models.user import User
from app.repositories import housekeeping_repo
from app.schemas.housekeeping import (
    HousekeepingIdentity,
    HousekeepingKeepCreate,
    HousekeepingSettingsUpdate,
)
from app.services.housekeeping import HousekeepingService
from app.services.housekeeping.describe import UPLOAD, describe
from tests.integration.test_housekeeping import Tenant, _days_ago
from tests.integration.test_housekeeping_access import _key
from tests.integration.test_housekeeping_auto_pause import _pass, _switch, _unread
from tests.integration.test_housekeeping_channels import _bot
from tests.integration.test_housekeeping_knowledge import _base, _source
from tests.integration.test_housekeeping_models import _keyed

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _named(tenant: Tenant, user_id: uuid.UUID | None, full_name: str) -> None:
    user = await tenant.db.get(User, user_id)
    assert user is not None
    user.full_name = full_name
    await tenant.db.flush()


async def _suggest(tenant: Tenant, resource_type: str, resource_id: uuid.UUID) -> None:
    await housekeeping_repo.add_finding(
        tenant.db,
        organization_id=tenant.org.id,
        resource_type=resource_type,
        resource_id=resource_id,
        rule="archived_long",
        reason_key="archived_long",
        params={"days": 200},
        estimated_monthly_usd=None,
        owner_user_id=None,
        evidence_as_of=_days_ago(10),
        now=_days_ago(10),
    )


class TestIdentity:
    async def test_each_type_carries_what_the_console_draws_it_with(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent()
        agent.avatar_url = "avatars/a.png"
        agent.avatar_color = 4
        routine = await tenant.routine(
            agent,
            schedule_kind="cron",
            interval_seconds=None,
            cron_expression="0 8 * * *",
            time_zone="Europe/Warsaw",
        )
        watch = await tenant.watch(tenant.owner, interval_minutes=90, is_active=True)
        bot = await _bot(db, tenant)
        model = await _keyed(tenant, provider="anthropic", model="claude-haiku-5-5")
        synced = await _base(tenant)
        await _source(tenant, synced)
        uploaded = await _base(tenant)
        key = await _key(tenant)
        workflow = await tenant.workflow()
        await db.flush()

        described = await describe(
            db,
            organization_id=tenant.org.id,
            resources=[
                ("agent", agent.id),
                ("routine", routine.id),
                ("watch", watch.id),
                ("channel_bot", bot.id),
                ("model_profile", model.id),
                ("knowledge_base", synced.id),
                ("knowledge_base", uploaded.id),
                ("api_key", key.id),
                ("workflow", workflow.id),
                ("mcp_connection", watch.connection_id),
            ],
        )

        def drawn(resource_type: str, resource_id: uuid.UUID) -> HousekeepingIdentity:
            return described[resource_type, resource_id].identity

        assert drawn("agent", agent.id) == HousekeepingIdentity(
            agent_slug=agent.slug, has_avatar=True, color_slot=4
        )
        assert drawn("routine", routine.id) == HousekeepingIdentity(
            schedule_kind="cron",
            cron_expression="0 8 * * *",
            time_zone="Europe/Warsaw",
            paused=True,
        )
        assert drawn("watch", watch.id) == HousekeepingIdentity(cadence_minutes=90, paused=False)
        assert drawn("channel_bot", bot.id) == HousekeepingIdentity(platform="telegram")
        assert drawn("model_profile", model.id) == HousekeepingIdentity(provider="anthropic")
        assert drawn("knowledge_base", synced.id) == HousekeepingIdentity(source_type="gdrive")
        assert drawn("knowledge_base", uploaded.id) == HousekeepingIdentity(source_type=UPLOAD)
        assert drawn("api_key", key.id) == HousekeepingIdentity(key_prefix=key.prefix)
        assert drawn("workflow", workflow.id) == HousekeepingIdentity()
        assert drawn("mcp_connection", watch.connection_id) == HousekeepingIdentity(
            mcp_url="https://mcp.example.com/sse"
        )
        assert described["routine", routine.id].parent_id == agent.id

    async def test_another_organizations_resources_are_never_described(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        theirs = await _base(other)
        await _source(other, theirs)
        mine = await _base(tenant)

        described = await describe(
            db,
            organization_id=tenant.org.id,
            resources=[("knowledge_base", theirs.id), ("knowledge_base", mine.id)],
        )

        assert set(described) == {("knowledge_base", mine.id)}
        assert described["knowledge_base", mine.id].identity.source_type == UPLOAD


class TestOwner:
    async def test_the_owner_is_named_by_their_full_name_and_never_by_an_email(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        await _named(tenant, tenant.owner.user_id, "Olivia Park")
        named = await tenant.agent()
        unnamed = await tenant.agent(owner=member)
        bot = await _bot(db, tenant)

        described = await describe(
            db,
            organization_id=tenant.org.id,
            resources=[("agent", named.id), ("agent", unnamed.id), ("channel_bot", bot.id)],
        )

        assert (
            described["agent", named.id].owner_user_id,
            described["agent", named.id].owner_name,
        ) == (
            tenant.owner.user_id,
            "Olivia Park",
        )
        member_user = await db.get(User, member.user_id)
        assert member_user is not None
        assert described["agent", unnamed.id].owner_user_id == member.user_id
        assert described["agent", unnamed.id].owner_name is None
        assert member_user.email not in repr(described)
        assert described["channel_bot", bot.id].owner_user_id is None

    async def test_a_routine_belongs_to_its_creator_and_a_watch_or_key_to_its_person(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        routine = await tenant.routine(await tenant.agent(), creator=member)
        watch = await tenant.watch(member)
        key = await _key(tenant, owner=member)

        described = await describe(
            db,
            organization_id=tenant.org.id,
            resources=[("routine", routine.id), ("watch", watch.id), ("api_key", key.id)],
        )

        assert {about.owner_user_id for about in described.values()} == {member.user_id}


class TestReads:
    async def test_a_finding_says_who_owns_its_resource_and_how_to_draw_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        await _named(tenant, tenant.owner.user_id, "Olivia Park")
        bot = await _bot(db, tenant, deactivated_days=200)
        await _suggest(tenant, "channel_bot", bot.id)
        key = await _key(tenant, revoked_at=_days_ago(200))
        await _suggest(tenant, "api_key", key.id)

        items = (await HousekeepingService(db).findings(tenant.owner)).items

        by_type = {item.resource_type: item for item in items}
        assert by_type["channel_bot"].identity.platform == "telegram"
        assert by_type["channel_bot"].owner_user_id is None
        assert by_type["api_key"].identity.key_prefix == key.prefix
        assert (by_type["api_key"].owner_user_id, by_type["api_key"].owner_name) == (
            tenant.owner.user_id,
            "Olivia Park",
        )

    async def test_a_planned_pause_names_the_resource_it_will_pause(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        agent = await tenant.agent(published=True)
        routine = await _unread(tenant, agent)
        await _switch(tenant)
        await _pass(tenant)

        [item] = (await HousekeepingService(db).planned_actions(tenant.owner)).items

        assert (item.resource_id, item.resource_name, item.parent_id) == (
            routine.id,
            "Daily digest",
            agent.id,
        )
        assert item.owner_user_id == tenant.owner.user_id
        assert item.identity.schedule_kind == "interval"


async def _keep(
    tenant: Tenant, by: AuthContext, resource_type: str, resource_id: uuid.UUID
) -> None:
    await HousekeepingService(tenant.db).record_keep(
        by,
        HousekeepingKeepCreate(
            resource_type=resource_type,
            resource_id=resource_id,
            reason="seasonal",
            duration="never",
        ),
    )


class TestHidden:
    async def test_everything_hidden_or_kept_is_listed_across_types_and_named(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        service = HousekeepingService(db)
        agent = await tenant.agent(archived_days=200)
        await _suggest(tenant, "agent", agent.id)
        [finding] = (await service.findings(tenant.owner)).items
        await service.snooze(tenant.owner, finding.id, "1w")
        bot = await _bot(db, tenant)
        await service.mute(tenant.owner, "channel_bot", bot.id)
        routine = await tenant.routine(await tenant.agent())
        await _keep(tenant, tenant.owner, "routine", routine.id)

        hidden = await service.hidden(tenant.owner)

        assert [(item.resource_type, item.resource_name) for item in hidden.snoozed] == [
            ("agent", agent.name)
        ]
        assert hidden.snoozed[0].snoozed_until is not None
        assert [(item.resource_type, item.resource_name) for item in hidden.muted] == [
            ("channel_bot", bot.name)
        ]
        assert [
            (item.resource_type, item.resource_name, item.parent_id) for item in hidden.kept
        ] == [("routine", "Daily digest", routine.agent_id)]

    async def test_a_member_sees_their_own_hiding_and_the_keeps_they_may_act_on(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        service = HousekeepingService(db)
        member = await tenant.person("member")
        theirs = await tenant.agent(owner=member, archived_days=200)
        others = await tenant.agent(archived_days=200)
        for agent in (theirs, others):
            await _suggest(tenant, "agent", agent.id)
        for person in (member, tenant.owner):
            for finding in (await service.findings(person)).items:
                await service.snooze(person, finding.id, "1m")
        await service.mute(tenant.owner, "channel_bot", (await _bot(db, tenant)).id)
        key = await _key(tenant, owner=member)
        await _keep(tenant, tenant.owner, "api_key", key.id)
        await _keep(tenant, tenant.owner, "routine", (await tenant.routine(others)).id)

        hidden = await service.hidden(member)

        assert [item.resource_id for item in hidden.snoozed] == [theirs.id]
        assert hidden.muted == []
        assert [item.resource_id for item in hidden.kept] == [key.id]

    async def test_another_organizations_hiding_never_appears(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        service = HousekeepingService(db)
        await service.mute(other.owner, "channel_bot", (await _bot(db, other)).id)
        await _keep(other, other.owner, "routine", (await other.routine(await other.agent())).id)

        hidden = await service.hidden(tenant.owner)

        assert (hidden.snoozed, hidden.muted, hidden.kept) == ([], [], [])
        assert len((await service.hidden(other.owner)).kept) == 1

    async def test_with_housekeeping_off_nothing_is_snoozed_or_kept(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        service = HousekeepingService(db)
        await _keep(
            tenant, tenant.owner, "routine", (await tenant.routine(await tenant.agent())).id
        )
        await service.update_settings(
            tenant.owner, HousekeepingSettingsUpdate.model_validate({"enabled": False})
        )

        hidden = await service.hidden(tenant.owner)

        assert (hidden.snoozed, hidden.kept) == ([], [])
