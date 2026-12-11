"""What the Housekeeping page draws each resource with, and who it says owns it."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AuthContext
from app.db.models.mcp_connection import McpConnection
from app.db.models.user import User
from app.db.models.watch import Watch
from app.repositories import housekeeping_repo
from app.schemas.housekeeping import (
    HousekeepingFindingRead,
    HousekeepingIdentity,
    HousekeepingKeepCreate,
    HousekeepingOwner,
    HousekeepingResourceType,
    HousekeepingSettingsUpdate,
)
from app.services.housekeeping import HousekeepingService
from app.services.housekeeping.describe import describe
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
        for days, connector in enumerate(("s3", "gdrive", "s3")):
            source = await _source(tenant, synced)
            source.connector_type, source.created_at = connector, _days_ago(10 - days)
        uploaded = await _base(tenant)
        key = await _key(tenant)
        workflow = await tenant.workflow()
        workflow.icon = "compass"
        plain = await tenant.workflow()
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
                ("workflow", plain.id),
                ("mcp_connection", watch.connection_id),
            ],
        )

        def drawn(resource_type: str, resource_id: uuid.UUID) -> HousekeepingIdentity:
            return described[resource_type, resource_id].identity

        assert drawn("agent", agent.id) == HousekeepingIdentity(
            slug=agent.slug, has_avatar=True, avatar_color=4
        )
        assert drawn("routine", routine.id) == HousekeepingIdentity(
            schedule_kind="cron",
            cron_expression="0 8 * * *",
            time_zone="Europe/Warsaw",
            active=False,
        )
        assert drawn("watch", watch.id) == HousekeepingIdentity(cadence_minutes=90, active=True)
        assert drawn("channel_bot", bot.id) == HousekeepingIdentity(platform="telegram")
        assert drawn("model_profile", model.id) == HousekeepingIdentity(provider="anthropic")
        assert drawn("knowledge_base", synced.id) == HousekeepingIdentity(
            source_types=["s3", "gdrive"]
        )
        assert drawn("knowledge_base", uploaded.id) == HousekeepingIdentity(source_types=[])
        assert drawn("api_key", key.id) == HousekeepingIdentity(prefix=key.prefix)
        assert drawn("workflow", workflow.id) == HousekeepingIdentity(icon="compass")
        assert drawn("workflow", plain.id) == HousekeepingIdentity()
        assert drawn("mcp_connection", watch.connection_id) == HousekeepingIdentity(
            server_url="https://mcp.example.com/sse"
        )
        assert described["routine", routine.id].parent_id == agent.id

    async def test_a_catalog_server_carries_its_mark(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        listed = await db.get(McpConnection, (await tenant.watch(tenant.owner)).connection_id)
        retired = await db.get(McpConnection, (await tenant.watch(tenant.owner)).connection_id)
        assert listed is not None and retired is not None
        listed.catalog_key, retired.catalog_key = "github", "no-longer-listed"
        await db.flush()

        described = await describe(
            db,
            organization_id=tenant.org.id,
            resources=[("mcp_connection", listed.id), ("mcp_connection", retired.id)],
        )

        assert described["mcp_connection", listed.id].identity == HousekeepingIdentity(
            server_url=listed.url, catalog_key="github", icon="github"
        )
        assert described["mcp_connection", retired.id].identity == HousekeepingIdentity(
            server_url=retired.url, catalog_key="no-longer-listed"
        )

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
        assert described["knowledge_base", mine.id].identity.source_types == []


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

        assert described["agent", named.id].owner == HousekeepingOwner.model_validate(
            {"user_id": tenant.owner.user_id, "name": "Olivia Park"}
        )
        member_user = await db.get(User, member.user_id)
        assert member_user is not None
        assert described["agent", unnamed.id].owner == HousekeepingOwner.model_validate(
            {"user_id": member.user_id, "name": None}
        )
        assert member_user.email not in repr(described)
        assert described["channel_bot", bot.id].owner is None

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

        assert {about.owner.user_id for about in described.values() if about.owner} == {
            member.user_id
        }
        assert all(about.owner is not None for about in described.values())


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
        assert by_type["channel_bot"].owner is None
        assert by_type["api_key"].identity.prefix == key.prefix
        read = by_type["api_key"].model_dump(mode="json")
        assert set(read["owner"]) == {"user_id", "name"}
        assert set(read["identity"]) == {
            "slug",
            "has_avatar",
            "avatar_color",
            "schedule_kind",
            "interval_seconds",
            "cron_expression",
            "time_zone",
            "active",
            "cadence_minutes",
            "platform",
            "provider",
            "server_url",
            "catalog_key",
            "icon",
            "source_types",
            "prefix",
        }
        assert by_type["api_key"].owner == HousekeepingOwner.model_validate(
            {"user_id": tenant.owner.user_id, "name": "Olivia Park"}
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
        assert item.owner is not None
        assert item.owner.user_id == tenant.owner.user_id
        assert item.identity.schedule_kind == "interval"


async def _keep(
    tenant: Tenant,
    by: AuthContext,
    resource_type: HousekeepingResourceType,
    resource_id: uuid.UUID,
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


class TestEveryType:
    async def test_keeps_and_mutes_of_every_type_are_listed_and_named(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        service = HousekeepingService(db)
        bot = await _bot(db, tenant)
        await service.mute(tenant.owner, "channel_bot", bot.id)
        routine = await tenant.routine(await tenant.agent())
        await _keep(tenant, tenant.owner, "routine", routine.id)
        key = await _key(tenant)
        await _keep(tenant, tenant.owner, "api_key", key.id)

        muted = (await service.mutes(tenant.owner, resource_type=None)).items
        kept = (await service.keeps(tenant.owner, resource_type=None)).items

        assert [(item.resource_type, item.resource_name) for item in muted] == [
            ("channel_bot", bot.name)
        ]
        assert sorted(
            (item.resource_type, item.resource_name, item.parent_id) for item in kept
        ) == [
            ("api_key", key.name, None),
            ("routine", "Daily digest", routine.agent_id),
        ]
        assert [
            item.resource_id
            for item in (await service.keeps(tenant.owner, resource_type="api_key")).items
        ] == [key.id]
        [kept_key] = [item for item in kept if item.resource_type == "api_key"]
        assert kept_key.identity.prefix == key.prefix
        assert kept_key.owner is not None and kept_key.owner.user_id == tenant.owner.user_id
        assert muted[0].identity.platform == "telegram"
        assert muted[0].owner is None
        for read in (kept_key, muted[0]):
            dumped = read.model_dump(mode="json")
            assert {"owner", "identity"} <= set(dumped)
            assert set(dumped["identity"]) == set(HousekeepingIdentity.model_fields)

    async def test_a_member_reads_their_own_mutes_and_the_keeps_they_may_act_on(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        service = HousekeepingService(db)
        member = await tenant.person("member")
        mine = await _key(tenant, owner=member)
        await service.mute(tenant.owner, "channel_bot", (await _bot(db, tenant)).id)
        await service.mute(member, "api_key", mine.id)
        await _keep(tenant, tenant.owner, "api_key", mine.id)
        await _keep(
            tenant, tenant.owner, "routine", (await tenant.routine(await tenant.agent())).id
        )

        muted = (await service.mutes(member, resource_type=None)).items
        kept = (await service.keeps(member, resource_type=None)).items

        assert [item.resource_id for item in muted] == [mine.id]
        assert [item.resource_id for item in kept] == [mine.id]

    async def test_another_organizations_keeps_and_mutes_never_appear(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        service = HousekeepingService(db)
        await service.mute(other.owner, "channel_bot", (await _bot(db, other)).id)
        await _keep(other, other.owner, "routine", (await other.routine(await other.agent())).id)

        assert (await service.mutes(tenant.owner, resource_type=None)).items == []
        assert (await service.keeps(tenant.owner, resource_type=None)).items == []
        assert len((await service.keeps(other.owner, resource_type=None)).items) == 1

    async def test_with_housekeeping_off_no_keep_is_listed(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        service = HousekeepingService(db)
        await _keep(
            tenant, tenant.owner, "routine", (await tenant.routine(await tenant.agent())).id
        )
        await service.update_settings(
            tenant.owner, HousekeepingSettingsUpdate.model_validate({"enabled": False})
        )

        assert (await service.keeps(tenant.owner, resource_type=None)).items == []


async def _watched(tenant: Tenant, *watches: Watch) -> None:
    for watch in watches:
        await housekeeping_repo.add_finding(
            tenant.db,
            organization_id=tenant.org.id,
            resource_type="watch",
            resource_id=watch.id,
            rule="routine_unread",
            reason_key="output_unread",
            params={"days": 40},
            estimated_monthly_usd=None,
            owner_user_id=None,
            evidence_as_of=_days_ago(10),
            now=_days_ago(10),
        )


class TestAWatchSAgent:
    async def test_is_on_its_owner_s_findings_keeps_and_mutes(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(published=True)
        watch = await tenant.watch(member, agent_id=agent.id, approved_sources={}, is_active=True)
        bare = await tenant.watch(member, is_active=True)
        await _watched(tenant, watch, bare)
        service = HousekeepingService(db)

        found = (await service.findings(member, resource_type="watch")).items
        await _keep(tenant, member, "watch", watch.id)
        await service.mute(member, "watch", bare.id)

        assert {item.resource_id: item.parent_id for item in found} == {
            watch.id: agent.id,
            bare.id: None,
        }
        [kept] = (await service.keeps(member, resource_type="watch")).items
        assert (kept.resource_id, kept.parent_id) == (watch.id, agent.id)
        [muted] = (await service.mutes(member, resource_type="watch")).items
        assert (muted.resource_id, muted.parent_id) == (bare.id, None)

    async def test_reaches_nobody_but_the_watch_s_owner_in_any_organization(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        agent = await tenant.agent(published=True)
        theirs = await tenant.watch(member, agent_id=agent.id, approved_sources={}, is_active=True)
        mine = await tenant.watch(
            tenant.owner, agent_id=agent.id, approved_sources={}, is_active=True
        )
        await _watched(tenant, theirs, mine)
        other = await Tenant(db).setup()
        service = HousekeepingService(db)

        def agents(items: list[HousekeepingFindingRead]) -> dict[uuid.UUID, uuid.UUID | None]:
            return {item.resource_id: item.parent_id for item in items}

        assert agents((await service.findings(member, resource_type="watch")).items) == {
            theirs.id: agent.id
        }
        assert agents((await service.findings(tenant.owner, resource_type="watch")).items) == {
            mine.id: agent.id
        }
        assert (await service.findings(other.owner, resource_type="watch")).items == []
        assert (
            await describe(db, organization_id=other.org.id, resources=[("watch", theirs.id)]) == {}
        )
