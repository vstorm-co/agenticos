"""The channel bot rules against a real database: bots nobody messages, and bots off for long.

What a mock cannot show: that "no message" is read from the last-use copy taken
from every chat of the bot; that a bot waits behind the agent it answers as
while that agent is itself suggested; that the time off is counted from the
moment every switch-off path records; and that a bot's suggestion reaches only
those who may manage channels, in its own organization.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent
from app.db.models.agent_exposure import AgentExposure
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.channel_session import ChannelSession
from app.db.models.housekeeping import HousekeepingFinding
from app.db.models.resource_last_use import ResourceLastUse
from app.repositories import resource_last_use as resource_last_use_repo
from app.schemas.channel_bot import ChannelBotUpdate
from app.schemas.housekeeping import HousekeepingSettingsUpdate
from app.services.channel_bot import ChannelBotService, seal_bot_token
from app.services.housekeeping import HousekeepingService
from tests.integration.test_housekeeping import NOW, Tenant, _days_ago

pytestmark = pytest.mark.anyio


@pytest.fixture
async def tenant(db: AsyncSession) -> Tenant:
    return await Tenant(db).setup()


async def _bot(
    db: AsyncSession,
    tenant: Tenant,
    *,
    created_days: int = 200,
    deactivated_days: int | None = None,
) -> ChannelBot:
    sealed = seal_bot_token("123:token", organization_id=tenant.org.id)
    bot = ChannelBot(
        organization_id=tenant.org.id,
        platform="telegram",
        name=f"Bot {uuid.uuid4().hex[:6]}",
        token_encrypted=sealed.ciphertext,
        secret_key_version=sealed.key_version,
        is_active=deactivated_days is None,
        deactivated_at=None if deactivated_days is None else _days_ago(deactivated_days),
    )
    db.add(bot)
    await db.flush()
    bot.created_at = _days_ago(created_days)
    await db.flush()
    return bot


async def _messaged(db: AsyncSession, tenant: Tenant, bot: ChannelBot, *, days_ago: int) -> None:
    db.add(
        ResourceLastUse(
            organization_id=tenant.org.id,
            resource_type="channel_bot",
            resource_id=bot.id,
            last_used_at=_days_ago(days_ago),
        )
    )
    await db.flush()


async def _chat(db: AsyncSession, bot: ChannelBot, *, days_ago: int) -> None:
    identity = ChannelIdentity(
        platform=bot.platform,
        platform_user_id=uuid.uuid4().hex,
        platform_username="someone",
    )
    db.add(identity)
    await db.flush()
    db.add(
        ChannelSession(
            bot_id=bot.id,
            identity_id=identity.id,
            platform_chat_id=uuid.uuid4().hex,
            last_message_at=_days_ago(days_ago),
        )
    )
    await db.flush()


async def _exposed(db: AsyncSession, tenant: Tenant, agent: Agent, bot: ChannelBot) -> None:
    db.add(
        AgentExposure(
            organization_id=tenant.org.id,
            agent_id=agent.id,
            surface=bot.platform,
            channel_bot_id=bot.id,
        )
    )
    await db.flush()


async def _ran(db: AsyncSession, tenant: Tenant, agent: Agent, *, days_ago: int) -> None:
    db.add(
        ResourceLastUse(
            organization_id=tenant.org.id,
            resource_type="agent",
            resource_id=agent.id,
            last_used_at=_days_ago(days_ago),
        )
    )
    await db.flush()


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


class TestBotUnused:
    async def test_sixty_days_without_a_message_is_suggested_for_deactivating(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        fresh = await _bot(db, tenant, created_days=59)
        due = await _bot(db, tenant, created_days=60)
        late = await _bot(db, tenant, created_days=61)
        recently = await _bot(db, tenant)
        await _messaged(db, tenant, recently, days_ago=10)
        long_ago = await _bot(db, tenant)
        await _messaged(db, tenant, long_ago, days_ago=90)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, fresh.id, "bot_unused") is None
        assert await _finding(db, recently.id, "bot_unused") is None
        flagged = await _finding(db, due.id, "bot_unused")
        assert flagged is not None
        assert flagged.resource_type == "channel_bot"
        assert flagged.reason_key == "no_message"
        assert flagged.estimated_monthly_usd is None
        assert flagged.params["last_message_at"] is None
        assert flagged.params["agents"] == 0
        assert await _finding(db, late.id, "bot_unused") is not None
        quiet = await _finding(db, long_ago.id, "bot_unused")
        assert quiet is not None
        assert quiet.params["last_message_at"] == _days_ago(90).isoformat()
        assert quiet.params["days"] == 90

    async def test_a_message_in_any_one_chat_keeps_the_bot(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        bot = await _bot(db, tenant)
        await _chat(db, bot, days_ago=120)
        await _chat(db, bot, days_ago=3)
        await resource_last_use_repo.aggregate(db, since=_days_ago(400), until=NOW)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, bot.id, "bot_unused") is None

    async def test_a_switched_off_bot_is_not_suggested_for_deactivating(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        off = await _bot(db, tenant, deactivated_days=10)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, off.id, "bot_unused") is None
        assert await _finding(db, off.id, "archived_long") is None

    async def test_a_bot_waits_behind_its_agent_and_is_judged_alone_once_the_agent_is_used(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        behind = await _bot(db, tenant)
        alone = await _bot(db, tenant)
        idle = await tenant.agent(created_days=200)
        await _exposed(db, tenant, idle, behind)
        used = await tenant.agent(created_days=200)
        await _ran(db, tenant, used, days_ago=5)
        await _exposed(db, tenant, used, alone)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, idle.id, "no_history") is not None
        assert await _finding(db, behind.id, "bot_unused") is None
        flagged = await _finding(db, alone.id, "bot_unused")
        assert flagged is not None
        assert flagged.params["agents"] == 1

    async def test_a_disabled_type_raises_nothing(self, db: AsyncSession, tenant: Tenant) -> None:
        bot = await _bot(db, tenant)
        service = HousekeepingService(db)
        await service.update_settings(
            tenant.owner,
            HousekeepingSettingsUpdate.model_validate(
                {"channel_bot": {"enabled": False, "days": 60}}
            ),
        )

        await service.compute(tenant.org.id, now=NOW)

        assert await _finding(db, bot.id, "bot_unused") is None


class TestDeactivatedLong:
    async def test_a_bot_off_past_the_delete_threshold_is_suggested_for_deletion(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        recent = await _bot(db, tenant, deactivated_days=179)
        due = await _bot(db, tenant, deactivated_days=180)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, recent.id, "archived_long") is None
        flagged = await _finding(db, due.id, "archived_long")
        assert flagged is not None
        assert flagged.reason_key == "deactivated_long"
        assert flagged.params["days"] == 180
        assert flagged.owner_user_id is None

    async def test_each_suggestion_drops_once_the_bot_changes_state(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        idle = await _bot(db, tenant)
        off = await _bot(db, tenant, deactivated_days=200)
        service = HousekeepingService(db)
        await service.compute(tenant.org.id, now=NOW)
        assert {f.resource_id for f in (await service.findings(tenant.owner)).items} >= {
            idle.id,
            off.id,
        }

        bots = ChannelBotService(db, tenant.org.id)
        await bots.deactivate(idle.id, tenant.owner)
        await bots.activate(off.id, tenant.owner)

        listed = {f.resource_id for f in (await service.findings(tenant.owner)).items}
        assert not {idle.id, off.id} & listed


class TestDeactivatedAt:
    async def test_deactivating_records_when_and_activating_clears_it(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        bot = await _bot(db, tenant)
        bots = ChannelBotService(db, tenant.org.id)

        off = await bots.deactivate(bot.id, tenant.owner)
        assert off.deactivated_at is not None
        stamped = off.deactivated_at

        again = await bots.deactivate(bot.id, tenant.owner)
        assert again.deactivated_at == stamped

        on = await bots.activate(bot.id, tenant.owner)
        assert on.deactivated_at is None

    async def test_an_update_switching_the_bot_records_and_clears_it_too(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        bot = await _bot(db, tenant)
        bots = ChannelBotService(db, tenant.org.id)

        off = await bots.update(bot.id, ChannelBotUpdate(is_active=False), tenant.owner)
        assert off.deactivated_at is not None

        renamed = await bots.update(bot.id, ChannelBotUpdate(name="Helpdesk"), tenant.owner)
        assert renamed.deactivated_at == off.deactivated_at

        on = await bots.update(bot.id, ChannelBotUpdate(is_active=True), tenant.owner)
        assert on.deactivated_at is None


class TestVisibility:
    async def test_a_bot_reaches_only_those_who_may_manage_channels(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        member = await tenant.person("member")
        bot = await _bot(db, tenant)
        await HousekeepingService(db).compute(tenant.org.id, now=NOW)
        service = HousekeepingService(db)

        listed = (await service.findings(tenant.owner, resource_type="channel_bot")).items
        assert [(f.resource_id, f.resource_name) for f in listed] == [(bot.id, bot.name)]
        assert bot.id not in {f.resource_id for f in (await service.findings(member)).items}

    async def test_another_organizations_bot_is_never_judged(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        other = await Tenant(db).setup()
        theirs = await _bot(db, other)
        off = await _bot(db, other, deactivated_days=300)

        await HousekeepingService(db).compute(tenant.org.id, now=NOW)

        assert await _finding(db, theirs.id, "bot_unused") is None
        assert await _finding(db, off.id, "archived_long") is None


class TestUsage:
    async def test_a_bots_usage_counts_its_chats_and_names_its_agent(
        self, db: AsyncSession, tenant: Tenant
    ) -> None:
        bot = await _bot(db, tenant)
        await _messaged(db, tenant, bot, days_ago=2)
        await _chat(db, bot, days_ago=2)
        await _chat(db, bot, days_ago=20)
        await _chat(db, bot, days_ago=40)
        agent = await tenant.agent(created_days=0)
        await _exposed(db, tenant, agent, bot)

        usage = await HousekeepingService(db).usage(tenant.owner, "channel_bot", bot.id)

        assert usage.last_used_at == _days_ago(2)
        assert usage.chats_30d == 2
        assert usage.mcp is None
        assert [(d.resource_type, d.resource_id) for d in usage.dependants] == [("agent", agent.id)]
        assert usage.hidden_dependants == 0
