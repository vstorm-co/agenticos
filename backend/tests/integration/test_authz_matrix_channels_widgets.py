"""The channels and widgets characterization matrix, `docs/plans/authz/m0/matrices/channels_widgets.yaml`.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module builds the rows a case
needs on the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML.

The public surfaces' principals are built the way production builds them:

- P-PUBLISHER and P-PUBLISHER-DEPARTED are `publisher_context` over the widget's
  stored `owner_user_id`, exactly as `EmbedSession._context` builds a visitor's
  turn; a departed publisher is removed through `MemberService.remove`.
- P-CHANNEL-IDENTITY is a chat account linked through `ChannelLinkService`
  (`request`, then `confirm` by the person), P-CHANNEL-UNLINKED one the inbound
  router created with no person behind it. Their context is not built here at
  all: `ChannelAgentRouter.answer_default` builds it.

No case reaches a model. A widget turn is asked as far as `get_runnable_spec`,
where every run surface decides `agents:run`; a channel turn runs through the
router up to `AgentRunnerService.execute`, which is replaced by that same
decision on the context the router handed it.
"""

import uuid
from collections.abc import Callable
from typing import Literal
from unittest.mock import patch
from uuid import UUID

import pytest

from app.agents.audience import derive_audience
from app.agents.memory_scope import memory_owner_key
from app.core.permissions import AuthContext
from app.db.models.agent import Agent
from app.db.models.agent_embed import AgentEmbed
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.resource_grant import GrantLevel, Visibility
from app.repositories import agent_embed_repo, channel_identity_repo
from app.schemas.agent_embed import EmbedCreate, EmbedRead, EmbedUpdate
from app.schemas.agent_exposure import ExposureCreate
from app.services.access import publisher_context
from app.services.agent_embed import AgentEmbedService
from app.services.agent_exposure import AgentExposureService
from app.services.agent_registry import AgentRegistryService
from app.services.channel_link import ChannelLinkService
from app.services.channels.base import IncomingMessage
from app.services.channels.mentions import ChannelAgentRouter
from app.services.member import MemberService
from tests.integration import authz_matrix
from tests.integration.authz_world import SEATS, Outcome, World, outcome, session_context

pytestmark = [pytest.mark.anyio, pytest.mark.security]

AGENT = "agent"
PRIVATE, ORG = Visibility.PRIVATE, Visibility.ORG
PLATFORM = "slack"

MATRIX = authz_matrix.load("channels_widgets")
SETUPS, case = authz_matrix.registry()


async def _setup_ctx(w: World, principal: str) -> AuthContext:
    """`principal`'s session context for building a case's rows, not recorded as its actor."""
    seat = SEATS[principal]
    assert seat.org is not None
    return await session_context(w.db, w.users[principal], w.org(seat.org))


async def _publish_embed(
    w: World, ctx: AuthContext, agent: Agent, kind: Literal["widget", "page"] = "widget"
) -> EmbedRead:
    """Publish `agent` as a widget or hosted page through the console's own service."""
    data = EmbedCreate.model_validate(
        {
            "agent_id": agent.id,
            "name": f"Embed {uuid.uuid4().hex[:6]}",
            "config": {"kind": kind},
            "allowed_origins": ["https://shop.example.com"] if kind == "widget" else [],
        }
    )
    return await AgentEmbedService(w.db).create(ctx, data)


async def _widget(
    w: World, publisher: str, agent: Agent, kind: Literal["widget", "page"] = "widget"
) -> AgentEmbed:
    """The row of a widget or hosted page `publisher` published, as a setup step."""
    created = await _publish_embed(w, await _setup_ctx(w, publisher), agent, kind)
    row = await agent_embed_repo.get(w.db, created.id, organization_id=agent.organization_id)
    assert row is not None
    return row


async def _depart(w: World, principal: str) -> None:
    """Remove `principal` from org A as its owner does in the console."""
    await MemberService(w.db).remove(
        w.org_a.id, w.users[principal].id, requester_id=w.users["P-OWNER"].id
    )


async def _publisher_ctx(w: World, principal: str, embed: AgentEmbed) -> AuthContext:
    """A visitor's turn on `embed`, built as `EmbedSession._context` builds it."""
    w.acted_as.add(principal)
    return await publisher_context(
        w.db, organization_id=embed.organization_id, publisher_user_id=embed.owner_user_id
    )


async def _widget_turn(w: World, principal: str, embed: AgentEmbed) -> Outcome:
    ctx = await _publisher_ctx(w, principal, embed)
    return await outcome(lambda: AgentRegistryService(w.db).get_runnable_spec(ctx, embed.agent_id))


async def _bot(w: World) -> ChannelBot:
    """A Slack bot in org A, as an admin registers it (the platform token check is skipped)."""
    bot = ChannelBot(
        organization_id=w.org_a.id, platform=PLATFORM, name="Support", token_encrypted="sealed"
    )
    w.db.add(bot)
    await w.db.flush()
    return bot


async def _bind(w: World, binder: str, agent: Agent, bot: ChannelBot) -> None:
    """Bind `agent` to `bot` through the Builder's own service, as `binder`."""
    await AgentExposureService(w.db).create(
        await _setup_ctx(w, binder), agent.id, ExposureCreate(channel_bot_id=bot.id)
    )


def _incoming(bot: ChannelBot, platform_user_id: str) -> IncomingMessage:
    return IncomingMessage(
        platform=PLATFORM,
        bot_id=str(bot.id),
        platform_user_id=platform_user_id,
        platform_chat_id="D1",
        chat_type="private",
        text="link",
    )


async def _linked(w: World, bot: ChannelBot, person: str) -> ChannelIdentity:
    """A chat account `person` linked by opening the bot's link URL while signed in."""
    links = ChannelLinkService(w.db)
    platform_user_id = f"U{uuid.uuid4().hex[:10]}"
    url = await links.request(_incoming(bot, platform_user_id))
    assert await links.confirm(url.rsplit("/", 1)[1], w.users[person].id) is not None
    identity = await channel_identity_repo.get_or_create(
        w.db, platform=PLATFORM, platform_user_id=platform_user_id
    )
    assert identity.user_id == w.users[person].id
    return identity


async def _unlinked(w: World) -> ChannelIdentity:
    """A chat account the inbound router created on its first message, linked to nobody."""
    return await channel_identity_repo.get_or_create(
        w.db, platform=PLATFORM, platform_user_id=f"U{uuid.uuid4().hex[:10]}"
    )


class _Reached(Exception):
    """The router handed a context to the run, which stops here, at the run decision."""


async def _channel_turn(
    w: World,
    principal: str,
    bot: ChannelBot,
    identity: ChannelIdentity,
    *,
    room: bool,
    text: str = "hello",
    seen: list[AuthContext] | None = None,
) -> Outcome:
    """One message on `bot` from `identity`, as `ChannelMessageRouter` hands it on.

    `room` is the router's `admit_unlinked` for a group chat under the default
    policy (`_admits_unlinked`); a direct message passes false. A text opening
    with `@` takes the mention path, `answer`, the rest `answer_default`.
    """
    w.acted_as.add(principal)
    router = ChannelAgentRouter(w.db)

    async def run_decision(ctx: AuthContext, agent_id: UUID, *_: object, **__: object) -> None:
        await AgentRegistryService(w.db).get_runnable_spec(ctx, agent_id)
        if seen is not None:
            seen.append(ctx)
        raise _Reached

    async def turn() -> object:
        answer = router.answer if text.startswith("@") else router.answer_default
        with patch.object(router.runner, "execute", new=run_decision):
            try:
                await answer(
                    text,
                    platform=PLATFORM,
                    organization_id=bot.organization_id,
                    bot_id=bot.id,
                    user_id=identity.user_id,
                    channel_identity_id=identity.id,
                    admit_unlinked=room,
                )
            except _Reached:
                return "reached"
        raise AssertionError("the router answered without asking for a run")

    return await outcome(turn)


@case("M-CHN-001")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    ctx = await w.ctx("P-BUILDER")
    return await outcome(lambda: _publish_embed(w, ctx, agent))


@case("M-CHN-002")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    ctx = await w.ctx("P-BUILDER")
    return await outcome(lambda: _publish_embed(w, ctx, agent))


@case("M-CHN-003")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    ctx = await w.ctx("P-BUILDER")
    return await outcome(lambda: _publish_embed(w, ctx, agent))


@case("M-CHN-004")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    ctx = await w.ctx("P-MEMBER")
    return await outcome(lambda: _publish_embed(w, ctx, agent))


@case("M-CHN-005")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-VIEWER", GrantLevel.EDIT)
    ctx = await w.ctx("P-VIEWER")
    return await outcome(lambda: _publish_embed(w, ctx, agent))


@case("M-CHN-006")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    ctx = await w.ctx("P-OTHER-ORG-OWNER")
    return await outcome(lambda: _publish_embed(w, ctx, agent))


@case("M-CHN-007")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    embed = await _widget(w, "P-BUILDER", agent)
    ctx = await w.ctx("P-ADMIN")
    return await outcome(
        lambda: AgentEmbedService(w.db).update(ctx, embed.id, EmbedUpdate(is_active=False))
    )


@case("M-CHN-008")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    embed = await _widget(w, "P-BUILDER", agent)
    ctx = await w.ctx("P-MEMBER")
    return await outcome(lambda: AgentEmbedService(w.db).delete(ctx, embed.id))


@case("M-CHN-009")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    await _widget(w, "P-OWNER", agent)
    ctx = await w.ctx("P-MEMBER")
    return await outcome(lambda: AgentEmbedService(w.db).list_for_agent(ctx, agent.id))


@case("M-CHN-010")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-KEY-READONLY", GrantLevel.EDIT)
    body = {
        "agent_id": str(agent.id),
        "name": "Shop widget",
        "config": {"kind": "widget"},
        "allowed_origins": ["https://shop.example.com"],
    }
    return await outcome(lambda: w.call("P-KEY-READONLY", "POST", "/agents/embeds", json=body))


@case("M-CHN-011")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    ctx = await w.ctx("P-APP-ADMIN-MEMBER")
    return await outcome(lambda: _publish_embed(w, ctx, agent))


@case("M-CHN-012")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    embed = await _widget(w, "P-BUILDER", agent)
    got = await _widget_turn(w, "P-PUBLISHER", embed)
    # #788: the turn stands in for a visitor nobody can name, so it has no person
    # and no memory store, although its user_id is the publisher.
    ctx = await publisher_context(
        w.db, organization_id=embed.organization_id, publisher_user_id=embed.owner_user_id
    )
    audience = derive_audience(
        user_id=ctx.user_id,
        subject_is_publisher_fallback=ctx.subject_is_publisher_fallback,
        room_key=None,
    )
    assert ctx.user_id == w.users["P-BUILDER"].id
    assert memory_owner_key(audience, allow_personal=True) is None
    return got


@case("M-CHN-013")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    embed = await _widget(w, "P-BUILDER", agent)
    return await _widget_turn(w, "P-PUBLISHER", embed)


@case("M-CHN-014")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    embed = await _widget(w, "P-BUILDER", agent)
    await _depart(w, "P-BUILDER")
    return await _widget_turn(w, "P-PUBLISHER-DEPARTED", embed)


@case("M-CHN-015")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    page = await _widget(w, "P-BUILDER", agent, kind="page")
    await _depart(w, "P-BUILDER")
    return await _widget_turn(w, "P-PUBLISHER-DEPARTED", page)


@case("M-CHN-016")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-BUILDER", GrantLevel.EDIT)
    embed = await _widget(w, "P-BUILDER", agent)
    await _depart(w, "P-BUILDER")
    return await _widget_turn(w, "P-PUBLISHER-DEPARTED", embed)


@case("M-CHN-017")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.group_grant(AGENT, agent.id, ["P-BUILDER"], GrantLevel.EDIT)
    embed = await _widget(w, "P-BUILDER", agent)
    await _depart(w, "P-BUILDER")
    return await _widget_turn(w, "P-PUBLISHER-DEPARTED", embed)


@case("M-CHN-018")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    embed = await _widget(w, "P-APP-ADMIN-MEMBER", agent)
    return await _widget_turn(w, "P-PUBLISHER", embed)


@case("M-CHN-019")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    bot = await _bot(w)
    ctx = await w.ctx("P-BUILDER")
    return await outcome(
        lambda: AgentExposureService(w.db).create(
            ctx, agent.id, ExposureCreate(channel_bot_id=bot.id)
        )
    )


@case("M-CHN-020")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-MEMBER", PRIVATE)
    bot = await _bot(w)
    ctx = await w.ctx("P-MEMBER")
    return await outcome(
        lambda: AgentExposureService(w.db).create(
            ctx, agent.id, ExposureCreate(channel_bot_id=bot.id)
        )
    )


@case("M-CHN-021")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OTHER-ORG-OWNER", PRIVATE)
    bot = await _bot(w)
    ctx = await w.ctx("P-OTHER-ORG-OWNER")
    return await outcome(
        lambda: AgentExposureService(w.db).create(
            ctx, agent.id, ExposureCreate(channel_bot_id=bot.id)
        )
    )


@case("M-CHN-022")
async def _(w: World) -> Outcome:
    theirs = await w.agent("P-OWNER", PRIVATE)
    bot = await _bot(w)
    exposure = await AgentExposureService(w.db).create(
        await _setup_ctx(w, "P-OWNER"), theirs.id, ExposureCreate(channel_bot_id=bot.id)
    )
    mine = await w.agent("P-BUILDER", PRIVATE)
    ctx = await w.ctx("P-BUILDER")
    return await outcome(lambda: AgentExposureService(w.db).delete(ctx, mine.id, exposure.id))


@case("M-CHN-023")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    await _bind(w, "P-OWNER", agent, await _bot(w))
    ctx = await w.ctx("P-MEMBER")
    return await outcome(lambda: AgentExposureService(w.db).list_for_agent(ctx, agent.id))


@case("M-CHN-024")
async def _(w: World) -> Outcome:
    await _bot(w)
    return await outcome(lambda: w.call("P-BUILDER", "GET", "/channels/bots"))


@case("M-CHN-025")
async def _(w: World) -> Outcome:
    await _bot(w)
    return await outcome(lambda: w.call("P-ADMIN", "GET", "/channels/bots"))


@case("M-CHN-026")
async def _(w: World) -> Outcome:
    bot = await _bot(w)
    return await outcome(
        lambda: w.call("P-OTHER-ORG-OWNER", "GET", f"/channels/bots/{bot.id}", org="B")
    )


@case("M-CHN-027")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    bot = await _bot(w)
    await _bind(w, "P-OWNER", agent, bot)
    identity = await _linked(w, bot, "P-MEMBER")
    seen: list[AuthContext] = []
    got = await _channel_turn(w, "P-CHANNEL-IDENTITY", bot, identity, room=False, seen=seen)
    # A linked member runs as themselves, so their memory is their own (#788).
    assert [(ctx.user_id, ctx.subject_is_publisher_fallback) for ctx in seen] == [
        (w.users["P-MEMBER"].id, False)
    ]
    return got


@case("M-CHN-028")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    bot = await _bot(w)
    await _bind(w, "P-BUILDER", agent, bot)
    identity = await _linked(w, bot, "P-MEMBER")
    return await _channel_turn(w, "P-CHANNEL-IDENTITY", bot, identity, room=False)


@case("M-CHN-029")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    bot = await _bot(w)
    await _bind(w, "P-BUILDER", agent, bot)
    seen: list[AuthContext] = []
    got = await _channel_turn(
        w, "P-CHANNEL-UNLINKED", bot, await _unlinked(w), room=True, seen=seen
    )
    # The binder stands in for the sender, flagged so no personal memory is written
    # into the binder's store (#788).
    assert [(ctx.user_id, ctx.subject_is_publisher_fallback) for ctx in seen] == [
        (w.users["P-BUILDER"].id, True)
    ]
    return got


@case("M-CHN-030")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    bot = await _bot(w)
    await _bind(w, "P-BUILDER", agent, bot)
    return await _channel_turn(w, "P-CHANNEL-UNLINKED", bot, await _unlinked(w), room=False)


@case("M-CHN-031")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    bot = await _bot(w)
    await _bind(w, "P-BUILDER", agent, bot)
    return await _channel_turn(
        w, "P-CHANNEL-UNLINKED", bot, await _unlinked(w), room=False, text="@nobody hello"
    )


@case("M-CHN-032")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    bot = await _bot(w)
    await _bind(w, "P-BUILDER", agent, bot)
    await _depart(w, "P-BUILDER")
    return await _channel_turn(w, "P-CHANNEL-UNLINKED", bot, await _unlinked(w), room=True)


@case("M-CHN-033")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    bot = await _bot(w)
    await _bind(w, "P-BUILDER", agent, bot)
    identity = await _linked(w, bot, "P-MEMBER")
    await _depart(w, "P-MEMBER")
    seen: list[AuthContext] = []
    got = await _channel_turn(w, "P-CHANNEL-IDENTITY", bot, identity, room=True, seen=seen)
    assert identity.user_id == w.users["P-MEMBER"].id, "removal leaves the link in place"
    assert [(ctx.user_id, ctx.subject_is_publisher_fallback) for ctx in seen] == [
        (w.users["P-BUILDER"].id, True)
    ]
    return got


@case("M-CHN-034")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    bot = await _bot(w)
    await _bind(w, "P-OWNER", agent, bot)
    identity = await _linked(w, bot, "P-MEMBER")
    await _depart(w, "P-MEMBER")
    return await _channel_turn(w, "P-CHANNEL-IDENTITY", bot, identity, room=False)


@case("M-CHN-035")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    bot = await _bot(w)
    await _bind(w, "P-OWNER", agent, bot)
    identity = await _linked(w, bot, "P-APP-ADMIN-MEMBER")
    return await _channel_turn(w, "P-CHANNEL-IDENTITY-APP-ADMIN", bot, identity, room=False)


@case("M-CHN-036")
async def _(w: World) -> Outcome:
    identity = await _linked(w, await _bot(w), "P-OWNER")
    return await outcome(lambda: w.call("P-MEMBER", "DELETE", f"/me/channel-link/{identity.id}"))


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_channels_widgets_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in channels_widgets.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
