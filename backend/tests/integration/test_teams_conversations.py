"""Where a Teams bot can post, against a real database (#1985, #3854).

The record is an upsert, the name survives an activity that carries none, and
only the agent's own bot's team channel, or a group chat the person talks to it
in, is ever a routine's target - all three are Postgres's answer, not a mock's.
"""

import uuid

import pytest

from app.db.models.agent import Agent
from app.db.models.agent_exposure import AgentExposure
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.channel_session import ChannelSession
from app.db.models.organization import Organization
from app.db.models.user import User
from app.repositories import teams_conversation_repo

pytestmark = pytest.mark.anyio

SERVICE = "https://smba.trafficmanager.net/emea/"


async def _bot(db, *, active: bool = True, beside: ChannelBot | None = None) -> ChannelBot:
    """A Teams bot in a new organization, or in `beside`'s."""
    if beside is None:
        user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@acme.com", hashed_password="x")
        db.add(user)
        await db.flush()
        org = Organization(
            id=uuid.uuid4(), name="Acme", slug=uuid.uuid4().hex[:12], created_by_user_id=user.id
        )
        db.add(org)
        await db.flush()
    organization_id = org.id if beside is None else beside.organization_id
    bot = ChannelBot(
        organization_id=organization_id,
        platform="teams",
        name="Support",
        token_encrypted="sealed",
        secret_key_version=1,
        is_active=active,
        webhook_mode=True,
    )
    db.add(bot)
    await db.flush()
    return bot


async def _record(db, bot: ChannelBot, key: str, kind: str, name: str | None, service=SERVICE):
    await teams_conversation_repo.record(
        db,
        organization_id=bot.organization_id,
        bot_id=bot.id,
        key=key,
        conversation_id=f"conv-{key}",
        service_url=service,
        tenant_id="t",
        conversation_type=kind,
        name=name,
    )


async def test_a_second_activity_moves_the_service_and_keeps_the_name(db) -> None:
    bot = await _bot(db)
    await _record(db, bot, "k1", "channel", "General")
    await _record(db, bot, "k1", "channel", None, service="https://smba.trafficmanager.net/amer/")

    row = await teams_conversation_repo.get_by_key(db, "k1")
    assert row is not None
    await db.refresh(row)
    assert row.name == "General"
    assert row.service_url.endswith("/amer/")


async def _agent_on(db, bot: ChannelBot, *, active: bool = True) -> Agent:
    agent = Agent(
        id=uuid.uuid4(),
        organization_id=bot.organization_id,
        slug=f"support-{uuid.uuid4().hex[:8]}",
        name="Support",
        draft_spec={},
    )
    db.add(agent)
    await db.flush()
    db.add(
        AgentExposure(
            id=uuid.uuid4(),
            organization_id=bot.organization_id,
            agent_id=agent.id,
            surface="teams",
            channel_bot_id=bot.id,
            is_active=active,
        )
    )
    await db.flush()
    return agent


async def _member(db) -> User:
    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex}@acme.com", hashed_password="x")
    db.add(user)
    await db.flush()
    return user


async def _talks_in(db, bot: ChannelBot, key: str, user: User | None, *, linked: bool = True):
    """A session for somebody who mentioned the bot in the conversation."""
    identity = ChannelIdentity(
        platform="teams",
        platform_user_id=uuid.uuid4().hex,
        user_id=user.id if user is not None else None,
        is_active=linked,
    )
    db.add(identity)
    await db.flush()
    db.add(ChannelSession(bot_id=bot.id, identity_id=identity.id, platform_chat_id=key))
    await db.flush()


@pytest.mark.security
async def test_a_routine_posts_to_a_channel_or_a_group_chat_its_creator_is_in(db) -> None:
    """A group chat is private to its participants: offered and accepted only for
    one whose member talks to the bot there through a linked account (#3854). A
    personal chat is never a target."""
    bot = await _bot(db)
    other = await _bot(db)
    agent = await _agent_on(db, bot)
    member, outsider, stranger_unlinked = await _member(db), await _member(db), await _member(db)
    for key, kind, name in (
        ("channel", "channel", "General"),
        ("group", "groupChat", None),
        ("quiet", "groupChat", None),
        ("personal", "personal", None),
    ):
        await _record(db, bot, key, kind, name)
    await _record(db, other, "elsewhere", "channel", "Theirs")
    await _talks_in(db, bot, "group", member)
    await _talks_in(db, bot, "personal", member)
    await _talks_in(db, bot, "quiet", None)
    await _talks_in(db, bot, "quiet", stranger_unlinked, linked=False)

    org = bot.organization_id

    async def offered(user: User | None) -> set[str]:
        rows = await teams_conversation_repo.list_postable(
            db, organization_id=org, user_id=user.id if user else None, agent_id=agent.id
        )
        return {row.key for row in rows}

    assert await offered(member) == {"channel", "group"}
    assert await offered(outsider) == {"channel"}
    assert await offered(stranger_unlinked) == {"channel"}
    assert await offered(None) == {"channel"}

    async def postable(key: str, user: User | None) -> bool:
        row = await teams_conversation_repo.get_by_key(db, key)
        assert row is not None
        return (
            await teams_conversation_repo.get_postable(
                db,
                row.id,
                organization_id=org,
                agent_id=agent.id,
                poster_user_id=user.id if user else None,
            )
            is not None
        )

    assert await postable("channel", outsider)
    assert await postable("group", member)
    assert not await postable("group", outsider)
    assert not await postable("group", None)
    assert not await postable("personal", member)
    assert not await postable("elsewhere", member)

    group = await teams_conversation_repo.get_by_key(db, "group")
    assert group is not None
    assert await teams_conversation_repo.is_participant(db, group.id, member.id)
    assert not await teams_conversation_repo.is_participant(db, group.id, outsider.id)


@pytest.mark.security
async def test_only_the_agents_own_bots_conversations_are_offered(db) -> None:
    """Another agent's bot does not post this agent's routine, nor does a paused binding."""
    bot = await _bot(db)
    mine = await _agent_on(db, bot)
    second = await _bot(db, beside=bot)
    theirs = await _agent_on(db, second)
    third = await _bot(db, beside=bot)
    paused = await _agent_on(db, third, active=False)
    await _record(db, bot, "mine", "channel", "General")
    await _record(db, second, "theirs", "channel", "Sales")
    await _record(db, third, "paused", "channel", "Ops")
    member = await _member(db)

    rows = await teams_conversation_repo.list_postable(
        db, organization_id=bot.organization_id, user_id=member.id, agent_id=mine.id
    )
    assert [row.key for row in rows] == ["mine"]
    assert (
        await teams_conversation_repo.list_postable(
            db, organization_id=bot.organization_id, user_id=member.id, agent_id=paused.id
        )
        == []
    )
    mine_channel = await teams_conversation_repo.get_by_key(db, "mine")
    assert mine_channel is not None
    assert (
        await teams_conversation_repo.get_postable(
            db,
            mine_channel.id,
            organization_id=bot.organization_id,
            agent_id=theirs.id,
            poster_user_id=member.id,
        )
        is None
    )
    unfiltered = await teams_conversation_repo.list_postable(
        db, organization_id=bot.organization_id, user_id=member.id, agent_id=None
    )
    assert {row.key for row in unfiltered} == {"mine", "theirs", "paused"}


async def test_a_switched_off_bots_conversations_are_not_offered(db) -> None:
    bot = await _bot(db, active=False)
    await _record(db, bot, "quiet", "channel", "General")

    assert await teams_conversation_repo.list_shared(db, organization_id=bot.organization_id) == []
