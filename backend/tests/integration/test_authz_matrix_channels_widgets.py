"""The channels and widgets characterization matrix, `docs/plans/authz/m0/matrices/channels_widgets.yaml`.

One test per case in the YAML, the pytest id being the case's ID. The YAML holds
each case's principal and expected answer; this module builds the rows a case
needs on the shared world and asks one public entry point, and
`authz_matrix.check` compares what happened with the YAML.

The public surfaces' principals are built the way production builds them:

- P-PUBLISHER and P-PUBLISHER-DEPARTED are `PrincipalService.for_public_surface` over the widget's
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
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.audience import derive_audience
from app.agents.capabilities.channel_tools._directory import ChannelDestination
from app.agents.memory_scope import memory_owner_key
from app.core.config import settings
from app.core.permissions import AuthContext, OrgRoleName
from app.core.security import create_access_token
from app.db.models.agent import Agent
from app.db.models.agent_embed import AgentEmbed
from app.db.models.agent_exposure import AgentExposure
from app.db.models.agent_run import AgentRun, ApprovalStatus, RunStatus, RunSurface, ToolApproval
from app.db.models.background_job import BackgroundJob
from app.db.models.channel_binding_request import BindingRequestKind
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.channel_observation import ChannelObservation
from app.db.models.channel_prompt import APPROVAL, ChannelPrompt
from app.db.models.conversation import Conversation, Message
from app.db.models.discord_role_mapping import DiscordRoleMapping
from app.db.models.notification import Notification, NotificationEventType
from app.db.models.project import Project
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.user import User
from app.repositories import (
    agent_embed_repo,
    agent_environment_repo,
    agent_exposure_repo,
    channel_identity_repo,
    channel_prompt_repo,
    channel_session_repo,
    conversation_share_repo,
    discord_role_mapping_repo,
    group_repo,
)
from app.schemas.agent_embed import EmbedCreate, EmbedRead, EmbedUpdate
from app.schemas.agent_exposure import ExposureCreate, ExposureUpdate
from app.schemas.channel_binding_request import BindingDeferred
from app.schemas.channel_observer import ChannelObservationConfig
from app.services.agent_embed import AgentEmbedService
from app.services.agent_exposure import AgentExposureService
from app.services.agent_registry import AgentRegistryService
from app.services.agent_runner import AgentRunnerService
from app.services.approvals import ApprovalService
from app.services.authz import PrincipalService
from app.services.channel_binding_requests import ChannelBindingRequestService, file_request
from app.services.channel_link import ChannelLinkService
from app.services.channels import continuation, observation
from app.services.channels.base import IncomingMessage, IncomingPress, press_value
from app.services.channels.identity_scope import vouch_requires_manual_link
from app.services.channels.mentions import ChannelAgentRouter
from app.services.channels.prompts import NOT_YOURS, ChannelPrompts
from app.services.channels.router import ChannelMessageRouter
from app.services.chat_participants import ChatParticipantService
from app.services.conversation_mentions import ConversationMentionService
from app.services.discord_role_mapping import DiscordRoleMappingService
from app.services.notification_center import NotificationCenterService
from app.services.session import SessionService
from app.services.user import UserService
from app.services.voice.session import still_allowed
from app.services.voice.starter import VoiceCaller
from app.worker.jobs import PROCESS_CHANNEL_PRESS, AnalyzeChannel, ChannelPress
from tests.integration import authz_matrix
from tests.integration.authz_world import (
    FILTERED_OUT,
    Outcome,
    World,
    outcome,
    refused_with,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

AGENT = "agent"
PRIVATE, ORG = Visibility.PRIVATE, Visibility.ORG
PLATFORM = "slack"

MATRIX = authz_matrix.load("channels_widgets")
SETUPS, case = authz_matrix.registry()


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
    created = await _publish_embed(w, await w.setup_ctx(publisher), agent, kind)
    row = await agent_embed_repo.get(w.db, created.id, organization_id=agent.organization_id)
    assert row is not None
    return row


async def _publisher_ctx(w: World, principal: str, embed: AgentEmbed) -> AuthContext:
    """A visitor's turn on `embed`, built as `EmbedSession._context` builds it."""
    w.acted_as.add(principal)
    return await PrincipalService(w.db).for_public_surface(
        organization_id=embed.organization_id, publisher_user_id=embed.owner_user_id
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
        await w.setup_ctx(binder), agent.id, ExposureCreate(channel_bot_id=bot.id)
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
    platform: str = PLATFORM,
    as_agent: bool = False,
) -> Outcome:
    """One message on `bot` from `identity`, as `ChannelMessageRouter` hands it on.

    `room` is the router's `admit_unlinked` for a group chat under the default
    policy (`_admits_unlinked`); a direct message passes false. `as_agent` is the
    router's decision that the sender is a stranger on a line that answers them. A text opening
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
                    platform=platform,
                    organization_id=bot.organization_id,
                    bot_id=bot.id,
                    user_id=identity.user_id,
                    channel_identity_id=identity.id,
                    admit_unlinked=room,
                    as_agent=as_agent,
                )
            except _Reached:
                return "reached"
        raise AssertionError("the router answered without asking for a run")

    return await outcome(turn)


async def _discord_mapping(w: World, role: str | None) -> tuple[ChannelBot, DiscordRoleMapping]:
    """A Discord bot of org A with one role mapping that places people in a group (and `role`)."""
    bot = ChannelBot(
        organization_id=w.org_a.id, platform="discord", name="Guild", token_encrypted="sealed"
    )
    w.db.add(bot)
    await w.db.flush()
    group = await group_repo.create(
        w.db,
        organization_id=w.org_a.id,
        name=f"Guild {uuid.uuid4().hex[:6]}",
        description=None,
        created_by_user_id=w.users["P-OWNER"].id,
    )
    mapping = await discord_role_mapping_repo.create(
        w.db,
        organization_id=w.org_a.id,
        channel_bot_id=bot.id,
        guild_id="G1",
        discord_role_id=f"R{uuid.uuid4().hex[:8]}",
        guild_name="Guild",
        discord_role_name="Staff",
        group_id=group.id,
        role=role,
        created_by_user_id=w.users["P-OWNER"].id,
    )
    return bot, mapping


def _phone_caller(ctx: AuthContext, agent: Agent, *, auth_token: str | None) -> VoiceCaller:
    """The caller of a call to `agent`, as the telephone runtime (no token) or a console socket builds it."""
    return VoiceCaller(
        ctx=ctx,
        user_id=ctx.user_id,
        user_name=None,
        surface="web",
        anonymous=False,
        auth_token=auth_token,
        embed_id=None,
        agent_id=agent.id,
        conversation_id=None,
    )


async def _still_allowed(w: World, caller: VoiceCaller, agent: Agent) -> Outcome:
    """A heartbeat's answer: the call goes on (`allowed`) or is cut (`principal_revoked`)."""
    ctx = await still_allowed(w.db, caller, agent_id=agent.id)
    return "principal_revoked" if ctx is None else "allowed"


async def _exposure(w: World, binder: str, agent: Agent) -> AgentExposure:
    """`binder` binds `agent` to a new Slack bot; the binding's row."""
    bound = await AgentExposureService(w.db).create(
        await w.setup_ctx(binder), agent.id, ExposureCreate(channel_bot_id=(await _bot(w)).id)
    )
    assert isinstance(bound, AgentExposure)
    return bound


def _participation(w: World) -> ChannelObservationConfig:
    """Automatic channel participation switched on, deciding with org A's chat model."""
    assert w.model_profile_a is not None
    return ChannelObservationConfig(enabled=True, model_profile_id=w.model_profile_a.id)


@dataclass
class _Parked:
    """A run `person` started in a chat of `bot`, parked on one call, and its prompt."""

    bot: ChannelBot
    run: AgentRun
    approval: ToolApproval
    prompt: ChannelPrompt
    identity: ChannelIdentity
    destination: ChannelDestination


async def _parked_in_chat(w: World, person: str, kind: Literal["platform", "ordinary"]) -> _Parked:
    """`person`'s chat run on P-OWNER's org-visible agent, parked on one pending call.

    Built the way a channel turn leaves it: a run on the platform's surface with its
    chat destination in `paused_state`, the chat's session and the sender's linked
    account, and the approval prompt the chat was shown. `platform` is a platform
    call that always asks, `ordinary` a gated tool of no special kind.
    """
    agent = await w.agent("P-OWNER", ORG)
    bot = await _bot(w)
    await _bind(w, "P-OWNER", agent, bot)
    identity = await _linked(w, bot, person)
    chat_id = "D1"
    await channel_session_repo.create(
        w.db, bot_id=bot.id, identity_id=identity.id, platform_chat_id=chat_id
    )
    destination = ChannelDestination(bot_id=bot.id, platform_chat_id=chat_id, private_chat=True)
    approval_id = uuid.uuid4()
    run = AgentRun(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        agent_id=agent.id,
        agent_version_id=agent.current_version_id,
        user_id=w.users[person].id,
        channel_identity_id=identity.id,
        status=RunStatus.AWAITING_APPROVAL.value,
        surface=PLATFORM,
        started_at=datetime.now(UTC),
        paused_state={
            "messages": [],
            "tool_call_ids": {str(approval_id): f"call-{approval_id.hex[:8]}"},
            "channel_destination": destination.model_dump(mode="json"),
        },
    )
    w.db.add(run)
    await w.db.flush()
    platform = kind == "platform"
    approval = await ApprovalService(w.db).request(
        approval_id=approval_id,
        organization_id=w.org_a.id,
        run_id=run.id,
        agent_id=agent.id,
        tool_id="agenticos_publish_agent" if platform else "send_email",
        tool_args={"agent_id": "x"} if platform else {"to": "customer@example.com"},
        always_asks=platform,
        platform_call=platform,
    )
    prompt = await channel_prompt_repo.create(
        w.db,
        organization_id=w.org_a.id,
        bot_id=bot.id,
        run_id=run.id,
        platform_chat_id=chat_id,
        kind=APPROVAL,
        approval_id=approval.id,
        choices=["Approve", "Reject"],
    )
    return _Parked(bot, run, approval, prompt, identity, destination)


async def _press_approve(w: World, principal: str, parked: _Parked, *, presser: str) -> Outcome:
    """`presser`'s linked chat account presses Approve on the call's prompt.

    The platform adapter is replaced and the run's resume is stopped, so no model
    and no network is reached; what the chat was told is read from the adapter.
    Refused with the rule's own words is `authorization_error`. The press queues
    its decision in the chat's queue (#3934), so the queued job is then taken as
    the worker takes it, through `ChannelPrompts.continue_press`.
    """
    w.acted_as.add(principal)
    identity = parked.identity if presser == "run" else await _linked(w, parked.bot, presser)
    adapter = MagicMock()
    adapter.acknowledge = AsyncMock()
    adapter.settle_prompt = AsyncMock()
    adapter.send_message = AsyncMock()
    resume = AsyncMock(return_value=None)
    press = IncomingPress(
        platform=PLATFORM,
        bot_id=str(parked.bot.id),
        platform_user_id=identity.platform_user_id,
        platform_chat_id=parked.prompt.platform_chat_id,
        value=press_value(parked.prompt.id.hex, 0),
    )
    with (
        patch("app.services.channels.prompts.get_adapter", return_value=adapter),
        patch("app.services.channels.prompts.unseal_bot_token", return_value="token"),
        patch.object(AgentRunnerService, "resume", resume),
    ):
        await ChannelPrompts(w.db).press(press)
        queued = (
            await w.db.execute(
                select(BackgroundJob).where(BackgroundJob.kind == PROCESS_CHANNEL_PRESS.kind)
            )
        ).scalar_one()
        await ChannelPrompts(w.db).continue_press(ChannelPress.model_validate(queued.payload))
    said = [call.args[1].text for call in adapter.send_message.await_args_list]
    if said == [NOT_YOURS]:
        return "authorization_error"
    assert not said, f"the chat was told something else: {said}"
    assert parked.approval.status == ApprovalStatus.APPROVED.value
    resume.assert_awaited_once()
    return "allowed"


async def _decide(w: World, parked: _Parked, decider: str) -> None:
    """`decider` approves the call in the console, as a setup step (not the case's action)."""
    await ApprovalService(w.db).decide(
        await w.setup_ctx(decider), parked.approval.id, approved=True
    )


async def _continue_in_chat(w: World, principal: str, parked: _Parked, *, decider: str) -> Outcome:
    """`decider` settles the run's last call elsewhere; the server continues it in the chat.

    The continuation opens a session of its own, so it is handed the world's. The
    run's resume is stopped. A refusal posts the chat a notice rather than raising:
    it is read from the reason `_refuse` was given, and reported as
    `authorization_error`.
    """
    w.acted_as.add(principal)

    @asynccontextmanager
    async def world_session() -> AsyncGenerator[AsyncSession]:
        yield w.db

    resume = AsyncMock(return_value=None)
    refuse = AsyncMock(wraps=continuation._refuse)
    with (
        patch.object(continuation, "get_db_context", world_session),
        patch.object(continuation, "_refuse", refuse),
        patch.object(AgentRunnerService, "resume", resume),
    ):
        await continuation.continue_in_chat(
            organization_id=w.org_a.id,
            run_id=parked.run.id,
            decider_user_id=w.users[decider].id,
            impersonator_id=None,
            destination=parked.destination,
            approval_id=parked.approval.id,
        )
    if refuse.await_count:
        assert refuse.await_args is not None
        assert refuse.await_args.args[-1] == "decider_cannot_decide", refuse.await_args.args
        resume.assert_not_awaited()
        return "authorization_error"
    resume.assert_awaited_once()
    return "allowed"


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
    response = await w.call("P-KEY-READONLY", "POST", "/agents/embeds", json=body)
    # Named, so the key's own scopes or the edit grant refusing later cannot stand in
    # for the route's refusal of every key.
    assert "API keys are not accepted on this endpoint" in response.text, response.text

    async def answered() -> httpx.Response:
        return response

    return await outcome(answered)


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
    ctx = await PrincipalService(w.db).for_public_surface(
        organization_id=embed.organization_id, publisher_user_id=embed.owner_user_id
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
    await w.remove("P-BUILDER")
    return await _widget_turn(w, "P-PUBLISHER-DEPARTED", embed)


@case("M-CHN-015")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    page = await _widget(w, "P-BUILDER", agent, kind="page")
    await w.remove("P-BUILDER")
    return await _widget_turn(w, "P-PUBLISHER-DEPARTED", page)


@case("M-CHN-016")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.grant(AGENT, agent.id, "P-BUILDER", GrantLevel.EDIT)
    embed = await _widget(w, "P-BUILDER", agent)
    await w.remove("P-BUILDER")
    return await _widget_turn(w, "P-PUBLISHER-DEPARTED", embed)


@case("M-CHN-017")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", PRIVATE)
    await w.group_grant(AGENT, agent.id, ["P-BUILDER"], GrantLevel.EDIT)
    embed = await _widget(w, "P-BUILDER", agent)
    await w.remove("P-BUILDER")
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
        await w.setup_ctx("P-OWNER"), theirs.id, ExposureCreate(channel_bot_id=bot.id)
    )
    assert isinstance(exposure, AgentExposure)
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
    await w.remove("P-BUILDER")
    return await _channel_turn(w, "P-CHANNEL-UNLINKED", bot, await _unlinked(w), room=True)


@case("M-CHN-033")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    bot = await _bot(w)
    await _bind(w, "P-BUILDER", agent, bot)
    identity = await _linked(w, bot, "P-MEMBER")
    await w.remove("P-MEMBER")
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
    await w.remove("P-MEMBER")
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


@case("M-CHN-037")
async def _(w: World) -> Outcome:
    bot, _mapping = await _discord_mapping(w, None)
    ctx = await w.ctx("P-BUILDER")
    return await refused_with(
        lambda: DiscordRoleMappingService(w.db).list_mappings(ctx, bot.id),
        "cannot manage Discord role mappings",
    )


@case("M-CHN-038")
async def _(w: World) -> Outcome:
    bot, _mapping = await _discord_mapping(w, None)
    ctx = await w.ctx("P-ADMIN")
    return await outcome(lambda: DiscordRoleMappingService(w.db).list_mappings(ctx, bot.id))


@case("M-CHN-039")
async def _(w: World) -> Outcome:
    bot, mapping = await _discord_mapping(w, "admin")
    ctx = await w.ctx("P-ADMIN")
    return await refused_with(
        lambda: DiscordRoleMappingService(w.db).delete(ctx, bot.id, mapping.id),
        "role your own does not outrank",
    )


@case("M-CHN-040")
async def _(w: World) -> Outcome:
    bot, mapping = await _discord_mapping(w, "member")
    ctx = await w.ctx("P-ADMIN")
    return await outcome(lambda: DiscordRoleMappingService(w.db).delete(ctx, bot.id, mapping.id))


@case("M-CHN-041")
async def _(w: World) -> Outcome:
    bot, mapping = await _discord_mapping(w, "admin")
    ctx = await w.ctx("P-OWNER")
    return await outcome(lambda: DiscordRoleMappingService(w.db).delete(ctx, bot.id, mapping.id))


@case("M-CHN-042")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    caller = _phone_caller(await w.ctx("P-APP-ADMIN-MEMBER"), agent, auth_token=None)
    # The flag is withdrawn mid-call; a viewer holds no agents:run, so a heartbeat
    # that read it again would end the call.
    w.users["P-APP-ADMIN-MEMBER"].is_app_admin = False
    await w.db.flush()
    return await _still_allowed(w, caller, agent)


@case("M-CHN-043")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    user = w.users["P-APP-ADMIN-MEMBER"]
    session = await SessionService(w.db).create_session(
        user_id=user.id, refresh_token=f"rt-{uuid.uuid4().hex}", signed_in=True
    )
    token = create_access_token(str(user.id), sid=str(session.id))
    caller = _phone_caller(await w.ctx("P-APP-ADMIN-MEMBER"), agent, auth_token=token)
    user.is_app_admin = False
    await w.db.flush()
    return await _still_allowed(w, caller, agent)


@case("M-CHN-044")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    exposure = await _exposure(w, "P-OWNER", agent)
    ctx = await w.ctx("P-APP-ADMIN-MEMBER")
    return await outcome(
        lambda: observation.validate_configuration(w.db, ctx, exposure, _participation(w))
    )


@case("M-CHN-045")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    exposure = await _exposure(w, "P-OWNER", agent)
    ctx = await w.ctx("P-APP-ADMIN-MEMBER")
    config = _participation(w)
    await observation.validate_configuration(w.db, ctx, exposure, config)
    # What `AgentExposureService.update` stores once that passes; M-CHN-068 runs the update
    # itself, this case is about the analysis that follows.
    await agent_exposure_repo.update(
        w.db,
        exposure=exposure,
        update_data={
            "observation": config.model_dump(mode="json"),
            "observation_user_id": ctx.user_id,
            "observation_generation": uuid.uuid4(),
        },
    )
    # A group message arrives, the window falls due and its analysis job is queued;
    # the worker then rebuilds the stored execution account without the flag.
    bot = await w.db.get(ChannelBot, exposure.channel_bot_id)
    assert bot is not None
    await observation.observe(
        w.db,
        bot,
        IncomingMessage(
            platform=PLATFORM,
            bot_id=str(bot.id),
            platform_user_id="U1",
            platform_chat_id="C1",
            chat_type="group",
            text="anyone here?",
            message_id="m1",
        ),
        addressed=False,
    )
    window = (
        await w.db.scalars(
            select(ChannelObservation).where(ChannelObservation.exposure_id == exposure.id)
        )
    ).one()
    assert await observation.sweep(w.db, now=datetime.now(UTC) + timedelta(days=1)) == 1
    payload = AnalyzeChannel(
        organization_id=w.org_a.id,
        observation_id=window.id,
        generation=window.generation,
        admission_hash=window.admission_hash,
        revision=window.revision,
        messages=window.messages,
    )
    return await refused_with(
        lambda: observation.analyze(w.db, payload), "can no longer manage channels"
    )


@case("M-CHN-046")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    exposure = await _exposure(w, "P-BUILDER", agent)
    ctx = await w.ctx("P-BUILDER")
    return await refused_with(
        lambda: observation.validate_configuration(w.db, ctx, exposure, _participation(w)),
        "requires Manage channels",
    )


@case("M-CHN-047")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    exposure = await _exposure(w, "P-OWNER", agent)
    ctx = await w.ctx("P-ADMIN")
    return await outcome(
        lambda: observation.validate_configuration(w.db, ctx, exposure, _participation(w))
    )


@case("M-CHN-048")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    bot = await _bot(w)
    await _bind(w, "P-BUILDER", agent, bot)
    identity = await _linked(w, bot, "P-DEACTIVATED")
    return await _channel_turn(w, "P-DEACTIVATED", bot, identity, room=False)


@case("M-CHN-049")
async def _(w: World) -> Outcome:
    parked = await _parked_in_chat(w, "P-OWNER", "ordinary")
    return await _press_approve(w, "P-CHANNEL-IDENTITY", parked, presser="P-MEMBER")


@case("M-CHN-050")
async def _(w: World) -> Outcome:
    parked = await _parked_in_chat(w, "P-MEMBER", "ordinary")
    return await _press_approve(w, "P-CHANNEL-IDENTITY", parked, presser="run")


@case("M-CHN-051")
async def _(w: World) -> Outcome:
    parked = await _parked_in_chat(w, "P-MEMBER", "platform")
    return await _press_approve(w, "P-CHANNEL-IDENTITY", parked, presser="run")


@case("M-CHN-052")
async def _(w: World) -> Outcome:
    parked = await _parked_in_chat(w, "P-MEMBER", "ordinary")
    return await _press_approve(w, "P-CHANNEL-IDENTITY-OWNER", parked, presser="P-OWNER")


@case("M-CHN-053")
async def _(w: World) -> Outcome:
    parked = await _parked_in_chat(w, "P-MEMBER", "ordinary")
    await _decide(w, parked, "P-OPERATOR")
    # Demoted between the decision and the continuation, which rebuilds the decider.
    await w.set_role("P-OPERATOR", OrgRoleName.MEMBER)
    return await _continue_in_chat(w, "P-OPERATOR", parked, decider="P-OPERATOR")


@case("M-CHN-054")
async def _(w: World) -> Outcome:
    parked = await _parked_in_chat(w, "P-MEMBER", "ordinary")
    await _decide(w, parked, "P-OPERATOR")
    return await _continue_in_chat(w, "P-OPERATOR", parked, decider="P-OPERATOR")


@case("M-CHN-055")
async def _(w: World) -> Outcome:
    parked = await _parked_in_chat(w, "P-MEMBER", "platform")
    await _decide(w, parked, "P-MEMBER")
    return await _continue_in_chat(w, "P-MEMBER", parked, decider="P-MEMBER")


async def _public_bot(w: World) -> ChannelBot:
    """A bot that answers unlinked direct messages, in an organization with a spending cap.

    The cap is what `refuse_without_ceiling` asks for, so the binding checks reached
    after it are the ones a case is about.
    """
    w.org_a.monthly_budget_usd = Decimal("100")
    bot = ChannelBot(
        organization_id=w.org_a.id,
        platform="whatsapp",
        name="Hotline",
        token_encrypted="sealed",
        access_policy={"answer_unlinked_direct": True},
    )
    w.db.add(bot)
    await w.db.flush()
    return bot


async def _bind_public(w: World, principal: str, agent: Agent, bot: ChannelBot) -> Outcome:
    """`principal` binds `agent` to `bot`; a request filed instead of a binding is `filtered_out`."""
    ctx = await w.ctx(principal)

    async def bind() -> object:
        answer = await AgentExposureService(w.db).create(
            ctx, agent.id, ExposureCreate(channel_bot_id=bot.id)
        )
        bound = await agent_exposure_repo.bound_to_bot(w.db, channel_bot_id=bot.id)
        if isinstance(answer, BindingDeferred):
            assert bound is None, "a request was filed and the binding was made as well"
            return FILTERED_OUT
        assert bound is not None and bound.id == answer.id
        return answer

    return await outcome(bind)


async def _paused_public_binding(w: World, agent: Agent, bot: ChannelBot) -> AgentExposure:
    """A binding of `agent` on `bot` that P-ADMIN made and paused, which pausing applies at once."""
    admin = await w.setup_ctx("P-ADMIN")
    service = AgentExposureService(w.db)
    exposure = await service.create(admin, agent.id, ExposureCreate(channel_bot_id=bot.id))
    assert isinstance(exposure, AgentExposure)
    paused = await service.update(admin, agent.id, exposure.id, ExposureUpdate(is_active=False))
    assert isinstance(paused, AgentExposure) and not paused.is_active
    return paused


async def _resume(w: World, principal: str, agent: Agent, exposure: AgentExposure) -> Outcome:
    """`principal` resumes a paused binding; a request filed instead leaves it paused."""
    ctx = await w.ctx(principal)

    async def resume() -> object:
        answer = await AgentExposureService(w.db).update(
            ctx, agent.id, exposure.id, ExposureUpdate(is_active=True)
        )
        await w.db.refresh(exposure)
        if isinstance(answer, BindingDeferred):
            assert not exposure.is_active, "a request was filed and the binding resumed as well"
            return FILTERED_OUT
        assert exposure.is_active
        return answer

    return await outcome(resume)


async def _pending_request(w: World, requester: str, agent: Agent, bot: ChannelBot) -> UUID:
    """A pending request to bind `agent` to `bot`, filed by `requester` as `file_request` files it."""
    request = await file_request(
        w.db,
        await w.setup_ctx(requester),
        bot_id=bot.id,
        agent_id=agent.id,
        kind=BindingRequestKind.BIND,
    )
    return request.id


async def _requests_of(
    w: World, principal: str, agent: Agent, target: UUID, control: UUID
) -> Outcome:
    """Whether the agent's pending requests, as `principal` reads them, include `target`."""
    ctx = await w.ctx(principal)

    async def listing() -> object:
        reads = await ChannelBindingRequestService(w.db).list_for_agent(ctx, agent.id)
        listed = {read.id for read in reads}
        assert control in listed, "the listing left out its control request"
        return reads if target in listed else FILTERED_OUT

    return await outcome(listing)


async def _notice(w: World, recipient: str, event: NotificationEventType) -> Notification:
    row = Notification(
        id=uuid.uuid4(),
        organization_id=w.org_a.id,
        recipient_user_id=w.users[recipient].id,
        event_type=event.value,
        occurrence_id=f"occ-{uuid.uuid4().hex[:8]}",
        summary="Something happened",
        in_app_visible=True,
    )
    w.db.add(row)
    await w.db.flush()
    return row


async def _inbox_shows(
    w: World, principal: str, target: Notification, control: Notification
) -> Outcome:
    """Whether `principal`'s inbox lists `target`, against a control row it must list."""
    ctx = await w.ctx(principal)

    async def listing() -> object:
        rows, _, _ = await NotificationCenterService(w.db).list_inbox(ctx, after=None, limit=50)
        listed = {row.id for row in rows}
        assert control.id in listed, "the inbox left out its control notice"
        return rows if target.id in listed else FILTERED_OUT

    return await outcome(listing)


@case("M-CHN-056")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    return await _bind_public(w, "P-BUILDER", agent, await _public_bot(w))


@case("M-CHN-057")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    return await _bind_public(w, "P-ADMIN", agent, await _public_bot(w))


@case("M-CHN-058")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    exposure = await _paused_public_binding(w, agent, await _public_bot(w))
    return await _resume(w, "P-BUILDER", agent, exposure)


@case("M-CHN-059")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    exposure = await _paused_public_binding(w, agent, await _public_bot(w))
    return await _resume(w, "P-ADMIN", agent, exposure)


@case("M-CHN-060")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    request_id = await _pending_request(w, "P-BUILDER", agent, await _public_bot(w))
    ctx = await w.ctx("P-BUILDER")
    return await outcome(lambda: ChannelBindingRequestService(w.db).decline(ctx, request_id))


@case("M-CHN-061")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    request_id = await _pending_request(w, "P-BUILDER", agent, await _public_bot(w))
    ctx = await w.ctx("P-ADMIN")
    return await outcome(lambda: ChannelBindingRequestService(w.db).approve(ctx, request_id))


@case("M-CHN-062")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    bot = await _public_bot(w)
    own = await _pending_request(w, "P-BUILDER", agent, bot)
    theirs = await _pending_request(w, "P-OWNER", agent, bot)
    return await _requests_of(w, "P-BUILDER", agent, theirs, own)


@case("M-CHN-063")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    bot = await _public_bot(w)
    own = await _pending_request(w, "P-BUILDER", agent, bot)
    theirs = await _pending_request(w, "P-OWNER", agent, bot)
    return await _requests_of(w, "P-ADMIN", agent, theirs, own)


@case("M-CHN-064")
async def _(w: World) -> Outcome:
    asked = await _notice(w, "P-MEMBER", NotificationEventType.CHANNEL_BINDING_REQUESTED)
    control = await _notice(w, "P-MEMBER", NotificationEventType.BUDGET_EXCEEDED)
    return await _inbox_shows(w, "P-MEMBER", asked, control)


@case("M-CHN-065")
async def _(w: World) -> Outcome:
    asked = await _notice(w, "P-ADMIN", NotificationEventType.CHANNEL_BINDING_REQUESTED)
    control = await _notice(w, "P-ADMIN", NotificationEventType.BUDGET_EXCEEDED)
    return await _inbox_shows(w, "P-ADMIN", asked, control)


async def _move_and_resume(w: World, principal: str) -> Outcome:
    """`principal` moves a paused public binding to another environment and resumes it in one change."""
    agent = await w.agent("P-BUILDER", PRIVATE)
    assert agent.current_version_id is not None
    exposure = await _paused_public_binding(w, agent, await _public_bot(w))
    environment = await agent_environment_repo.create(
        w.db,
        organization_id=w.org_a.id,
        agent_id=agent.id,
        name="staging",
        version_id=agent.current_version_id,
    )
    ctx = await w.ctx(principal)
    return await outcome(
        lambda: AgentExposureService(w.db).update(
            ctx,
            agent.id,
            exposure.id,
            ExposureUpdate(is_active=True, environment_id=environment.id),
        ),
        refused_by="as two requests",
    )


@case("M-CHN-066")
async def _(w: World) -> Outcome:
    return await _move_and_resume(w, "P-BUILDER")


@case("M-CHN-067")
async def _(w: World) -> Outcome:
    return await _move_and_resume(w, "P-ADMIN")


@case("M-CHN-068")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-OWNER", ORG)
    exposure = await _exposure(w, "P-OWNER", agent)
    ctx = await w.ctx("P-APP-ADMIN-MEMBER")
    result = await outcome(
        lambda: AgentExposureService(w.db).update(
            ctx, agent.id, exposure.id, ExposureUpdate(observation=_participation(w))
        )
    )
    if result == "allowed":
        await w.db.refresh(exposure)
        assert exposure.observation_user_id == ctx.user_id
        assert exposure.observation is not None
        assert exposure.observation["enabled"] is True
    return result


@case("M-CHN-069")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", PRIVATE)
    exposure = await _exposure(w, "P-BUILDER", agent)
    ctx = await w.ctx("P-BUILDER")
    result = await refused_with(
        lambda: AgentExposureService(w.db).update(
            ctx, agent.id, exposure.id, ExposureUpdate(observation=_participation(w))
        ),
        "requires Manage channels",
    )
    await w.db.refresh(exposure)
    assert exposure.observation_user_id is None
    return result


async def _public_line(
    w: World, *, bound_visibility: Visibility = PRIVATE
) -> tuple[ChannelBot, Agent]:
    """A WhatsApp bot that answers strangers, bound by P-ADMIN to an agent of P-BUILDER's.

    Binding a public line takes channels:manage, which P-BUILDER lacks (M-CHN-056).
    """
    agent = await w.agent("P-BUILDER", bound_visibility)
    bot = await _public_bot(w)
    await _bind(w, "P-ADMIN", agent, bot)
    return bot, agent


async def _public_turn(
    w: World, principal: str, bot: ChannelBot, identity: ChannelIdentity
) -> tuple[Outcome, AuthContext]:
    """A direct message on the public line as the router hands it on, and the context the run got."""
    seen: list[AuthContext] = []
    got = await _channel_turn(
        w,
        principal,
        bot,
        identity,
        room=True,
        platform="whatsapp",
        as_agent=True,
        seen=seen,
    )
    [ctx] = seen
    return got, ctx


@case("M-CHN-070")
async def _(w: World) -> Outcome:
    bot, _agent = await _public_line(w)
    other = await w.agent("P-BUILDER", PRIVATE)
    got, ctx = await _public_turn(w, "P-STRANGER-ON-PUBLIC-LINE", bot, await _unlinked(w))
    assert ctx.acts_as_agent and ctx.user_id is None and ctx.role == "anonymous"
    # The binding's creator's standing is not lent: only the served agent is reachable.
    assert await outcome(lambda: AgentRegistryService(w.db).get_runnable_spec(ctx, other.id)) == (
        "not_found"
    )
    return got


@case("M-CHN-071")
async def _(w: World) -> Outcome:
    bot, _agent = await _public_line(w, bound_visibility=ORG)
    identity = await _linked(w, bot, "P-MEMBER")
    got, ctx = await _public_turn(w, "P-CHANNEL-IDENTITY", bot, identity)
    assert ctx.user_id == w.users["P-MEMBER"].id and not ctx.acts_as_agent
    return got


@case("M-CHN-072")
async def _(w: World) -> Outcome:
    bot, _agent = await _public_line(w, bound_visibility=ORG)
    identity = await _linked(w, bot, "P-MEMBER")
    await w.remove("P-MEMBER")
    got, ctx = await _public_turn(w, "P-CHANNEL-IDENTITY-DEPARTED", bot, identity)
    assert ctx.acts_as_agent and ctx.user_id is None
    return got


@case("M-CHN-098")
async def _(w: World) -> Outcome:
    bot, _agent = await _public_line(w, bound_visibility=ORG)
    identity = await _linked(w, bot, "P-DEACTIVATED")
    got, ctx = await _public_turn(w, "P-DEACTIVATED", bot, identity)
    # The membership row outlives the deactivation; only get_active tells the two apart.
    assert ctx.acts_as_agent and ctx.user_id is None
    return got


def _whatsapp_message(bot: ChannelBot) -> IncomingMessage:
    return IncomingMessage(
        platform="whatsapp",
        bot_id=str(bot.id),
        platform_user_id="4915100000000",
        platform_chat_id="4915100000000",
        chat_type="private",
        text="hello",
    )


async def _admits_stranger(bot: ChannelBot, incoming: IncomingMessage) -> Outcome:
    """Whether the router would answer this message's sender as a stranger; `False` is left out."""
    return await outcome(lambda: _answered(ChannelMessageRouter().admits_stranger(incoming, bot)))


async def _answered(admitted: bool) -> object:
    return "answered" if admitted else FILTERED_OUT


@case("M-CHN-073")
async def _(w: World) -> Outcome:
    w.acted_as.add("P-STRANGER-ON-PUBLIC-LINE")
    bot = await _public_bot(w)
    return await _admits_stranger(bot, _whatsapp_message(bot))


@case("M-CHN-074")
async def _(w: World) -> Outcome:
    w.acted_as.add("P-STRANGER-ON-PUBLIC-LINE")
    bot = await _public_bot(w)
    bot.platform = PLATFORM
    return await _admits_stranger(bot, _whatsapp_message(bot))


@case("M-CHN-075")
async def _(w: World) -> Outcome:
    w.acted_as.add("P-STRANGER-ON-PUBLIC-LINE")
    bot = await _public_bot(w)
    bot.access_policy = {"answer_unlinked_direct": True, "require_link": True}
    return await _admits_stranger(bot, _whatsapp_message(bot))


async def _prepare_as_agent(w: World, *, cap: Decimal | None) -> Outcome:
    """A stranger's run opened as far as `AgentRunnerService.prepare`, which asks for the ceiling."""
    agent = await w.agent("P-BUILDER", PRIVATE)
    w.org_a.monthly_budget_usd = cap
    await w.db.flush()
    ctx = PrincipalService(MagicMock()).for_agent_identity(
        organization_id=w.org_a.id, agent_id=agent.id
    )
    w.acted_as.add("P-STRANGER-ON-PUBLIC-LINE")

    async def prepared() -> object:
        with patch("app.services.agent_runner.build_agent"):
            return await AgentRunnerService(w.db).prepare(
                ctx, agent.id, surface=RunSurface.WHATSAPP
            )

    return await outcome(prepared, refused_by="This line is not answering")


@case("M-CHN-076")
async def _(w: World) -> Outcome:
    return await _prepare_as_agent(w, cap=None)


@case("M-CHN-077")
async def _(w: World) -> Outcome:
    return await _prepare_as_agent(w, cap=Decimal("100"))


async def _oidc_holder(w: World, name: str, *, totp: bool = False) -> User:
    """An active account that signed in through this deployment's issuer under `name`."""
    user = User(
        id=uuid.uuid4(),
        email=f"{uuid.uuid4().hex}@example.com",
        is_active=True,
        oauth_provider="oidc",
        oauth_id=f"{settings.OIDC_ISSUER.rstrip('/')}#{uuid.uuid4().hex}",
        totp_secret="sealed" if totp else None,
    )
    w.db.add(user)
    await w.db.flush()
    await UserService(w.db).record_oidc_username(user, name)
    return user


async def _matrix_identity(w: World, *, vouched: str | None = None) -> ChannelIdentity:
    identity = ChannelIdentity(
        platform="matrix",
        platform_user_id=f"@{uuid.uuid4().hex[:8]}:example.org",
        server_url="https://matrix.example.org",
        vouched_username=vouched,
    )
    w.db.add(identity)
    await w.db.flush()
    return identity


async def _vouch(
    w: World, name: str, *, holder: User, identity: ChannelIdentity, acr: str = ""
) -> Outcome:
    """The platform vouches for `name`; a vouch that links nobody is `filtered_out`."""
    w.acted_as.add("P-CHANNEL-UNLINKED")

    async def vouched() -> object:
        with (
            patch.object(settings, "OIDC_ISSUER", "https://id.example.org/current"),
            patch.object(settings, "OIDC_REQUIRED_ACR_VALUES", acr),
        ):
            linked = await ChannelLinkService(w.db).link_vouched_username(identity, name)
        if not linked:
            assert identity.user_id is None
            return FILTERED_OUT
        assert identity.user_id == holder.id
        return linked

    return await outcome(vouched)


@case("M-CHN-078")
async def _(w: World) -> Outcome:
    with patch.object(settings, "OIDC_ISSUER", "https://id.example.org/current"):
        holder = await _oidc_holder(w, "ada")
    return await _vouch(w, "ada", holder=holder, identity=await _matrix_identity(w))


@case("M-CHN-079")
async def _(w: World) -> Outcome:
    with patch.object(settings, "OIDC_ISSUER", "https://id.example.org/current"):
        holder = await _oidc_holder(w, "ada", totp=True)
    return await _vouch(w, "ada", holder=holder, identity=await _matrix_identity(w))


@case("M-CHN-080")
async def _(w: World) -> Outcome:
    with patch.object(settings, "OIDC_ISSUER", "https://id.example.org/current"):
        holder = await _oidc_holder(w, "ada")
    return await _vouch(
        w, "ada", holder=holder, identity=await _matrix_identity(w), acr="urn:example:mfa"
    )


@case("M-CHN-081")
async def _(w: World) -> Outcome:
    with patch.object(settings, "OIDC_ISSUER", "https://id.example.org/current"):
        holder = await _oidc_holder(w, "ada")
        await _oidc_holder(w, "ada")
    return await _vouch(w, "ada", holder=holder, identity=await _matrix_identity(w))


async def _needs_manual_link(w: World, *, org_requires_mfa: bool) -> Outcome:
    """Whether a Matrix account linked by a name vouch has to link by hand here; `filtered_out` if so."""
    w.org_a.require_mfa = org_requires_mfa
    await w.db.flush()
    identity = await _matrix_identity(w, vouched="ada")
    w.acted_as.add("P-CHANNEL-UNLINKED")

    async def decided() -> object:
        relink = await vouch_requires_manual_link(w.db, w.org_a.id, identity)
        return FILTERED_OUT if relink else relink

    return await outcome(decided)


@case("M-CHN-082")
async def _(w: World) -> Outcome:
    return await _needs_manual_link(w, org_requires_mfa=True)


@case("M-CHN-083")
async def _(w: World) -> Outcome:
    return await _needs_manual_link(w, org_requires_mfa=False)


async def _code_page(w: World, principal: str, *, impersonated: bool) -> httpx.Response:
    """The page of a WhatsApp link request P-MEMBER confirmed, read by P-MEMBER or by an impersonator."""
    bot = await _public_bot(w)
    service = ChannelLinkService(w.db)
    url = await service.request(_whatsapp_message(bot))
    token = url.rsplit("/", 1)[1]
    request = await service.confirm(token, w.users["P-MEMBER"].id)
    assert request is not None and request.confirm_code
    path = f"/me/channel-link/{token}"
    if not impersonated:
        w.acted_as.add(principal)
        response = await w.call("P-MEMBER", "GET", path)
    else:
        response = await w.present(principal, await w.impersonate(), "GET", path)
    assert response.status_code == 200 and response.json()["awaiting_code"] is True
    code = response.json()["confirm_code"]
    assert code == (None if impersonated else request.confirm_code)
    return response


@case("M-CHN-084")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _code_page(w, "P-IMPERSONATED", impersonated=True))


@case("M-CHN-085")
async def _(w: World) -> Outcome:
    return await outcome(lambda: _code_page(w, "P-MEMBER", impersonated=False))


async def _left_out() -> object:
    return FILTERED_OUT


async def _chat(w: World, owner: str) -> Conversation:
    conversation = Conversation(
        id=uuid.uuid4(), user_id=w.users[owner].id, organization_id=w.org_a.id, title="Chat"
    )
    w.db.add(conversation)
    await w.db.flush()
    return conversation


async def _who_can_open(
    w: World, caller: str, conversation: Conversation, people: list[str]
) -> list[tuple[str, bool, bool]]:
    w.acted_as.add(caller)
    answers = await ConversationMentionService(w.db).access(
        user_id=w.users[caller].id,
        organization_id=w.org_a.id,
        conversation_id=conversation.id,
        project_id=None,
        people=[w.users[name].id for name in people],
    )
    by_id = {item.user_id: item for item in answers}
    return [
        (name, by_id[w.users[name].id].can_open, by_id[w.users[name].id].can_share)
        for name in people
    ]


@case("M-CHN-086")
async def _(w: World) -> Outcome:
    chat = await _chat(w, "P-MEMBER")
    await conversation_share_repo.create(
        w.db,
        conversation_id=chat.id,
        shared_by=w.users["P-MEMBER"].id,
        shared_with=w.users["P-OPERATOR"].id,
        permission="view",
    )
    shown = await _who_can_open(w, "P-MEMBER", chat, ["P-BUILDER", "P-OPERATOR"])
    # The reader keeps their place; the teammate it was not shared with is left out and can be offered it.
    assert shown == [("P-BUILDER", False, True), ("P-OPERATOR", True, False)]
    return await outcome(_left_out)


@case("M-CHN-087")
async def _(w: World) -> Outcome:
    chat = await _chat(w, "P-MEMBER")
    await conversation_share_repo.create(
        w.db,
        conversation_id=chat.id,
        shared_by=w.users["P-MEMBER"].id,
        shared_with=w.users["P-OPERATOR"].id,
        permission="edit",
    )
    shown = await _who_can_open(w, "P-OPERATOR", chat, ["P-BUILDER"])
    assert shown == [("P-BUILDER", False, False)]
    return await outcome(_left_out)


@case("M-CHN-088")
async def _(w: World) -> Outcome:
    project = Project(
        organization_id=w.org_a.id, owner_user_id=w.users["P-BUILDER"].id, name="Hidden"
    )
    w.db.add(project)
    await w.db.flush()
    w.acted_as.add("P-MEMBER")
    return await outcome(
        lambda: ConversationMentionService(w.db).access(
            user_id=w.users["P-MEMBER"].id,
            organization_id=w.org_a.id,
            conversation_id=None,
            project_id=project.id,
            people=[w.users["P-BUILDER"].id],
        )
    )


@case("M-CHN-089")
async def _(w: World) -> Outcome:
    project = Project(organization_id=w.org_a.id, owner_user_id=w.users["P-BUILDER"].id, name="Own")
    w.db.add(project)
    await w.db.flush()
    w.acted_as.add("P-BUILDER")
    return await outcome(
        lambda: ConversationMentionService(w.db).access(
            user_id=w.users["P-BUILDER"].id,
            organization_id=w.org_a.id,
            conversation_id=None,
            project_id=project.id,
            people=[w.users["P-MEMBER"].id],
        )
    )


async def _admit(w: World, principal: str, agent: Agent) -> Outcome:
    w.acted_as.add(principal)
    return await outcome(
        lambda: ChatParticipantService(w.db).admit(
            user_id=w.users[principal].id, organization_id=w.org_a.id, agent_ids=[agent.id]
        )
    )


@case("M-CHN-090")
async def _(w: World) -> Outcome:
    return await _admit(w, "P-MEMBER", await w.agent("P-BUILDER", ORG))


@case("M-CHN-091")
async def _(w: World) -> Outcome:
    return await _admit(w, "P-MEMBER", await w.agent("P-BUILDER", PRIVATE))


@case("M-CHN-092")
async def _(w: World) -> Outcome:
    agent = await w.agent("P-BUILDER", ORG)
    await w.remove("P-MEMBER")
    return await _admit(w, "P-MEMBER", agent)


@case("M-CHN-099")
async def _(w: World) -> Outcome:
    return await _admit(w, "P-DEACTIVATED", await w.agent("P-BUILDER", ORG))


@case("M-CHN-096")
async def _(w: World) -> Outcome:
    return await _admit(w, "P-VIEWER", await w.agent("P-BUILDER", ORG))


async def _answered_by(w: World, chat: Conversation, agents: list[Agent]) -> None:
    for ordinal, agent in enumerate(agents, start=1):
        w.db.add(
            Message(
                id=uuid.uuid4(),
                conversation_id=chat.id,
                ordinal=ordinal,
                role="assistant",
                agent_id=agent.id,
                content="An answer.",
            )
        )
    await w.db.flush()


@case("M-CHN-093")
async def _(w: World) -> Outcome:
    kept = await w.agent("P-BUILDER", ORG)
    private = await w.agent("P-BUILDER", PRIVATE)
    answering = await w.agent("P-BUILDER", ORG)
    chat = await _chat(w, "P-MEMBER")
    await _answered_by(w, chat, [kept, private, answering])
    w.acted_as.add("P-MEMBER")
    others = await ChatParticipantService(w.db).others(
        user_id=w.users["P-MEMBER"].id,
        organization_id=w.org_a.id,
        conversation_id=chat.id,
        answering=answering.id,
    )
    # An agent the person may no longer run is left out, not refused; the other is kept.
    assert [participant.agent_id for participant in others] == [kept.id]
    return await outcome(_left_out)


@case("M-CHN-097")
async def _(w: World) -> Outcome:
    seen = await w.agent("P-BUILDER", ORG)
    answering = await w.agent("P-BUILDER", ORG)
    chat = await _chat(w, "P-VIEWER")
    await _answered_by(w, chat, [seen, answering])
    w.acted_as.add("P-VIEWER")
    others = await ChatParticipantService(w.db).others(
        user_id=w.users["P-VIEWER"].id,
        organization_id=w.org_a.id,
        conversation_id=chat.id,
        answering=answering.id,
    )
    # The viewer sees the other agent but holds no agents:run: it is left out, not refused.
    assert others == []
    return await outcome(_left_out)


async def _reserve(w: World, *, limit: int) -> Outcome:
    first = await w.agent("P-BUILDER", ORG)
    second = await w.agent("P-BUILDER", ORG)
    chat = await _chat(w, "P-MEMBER")
    w.org_a.max_agents_per_chat = limit
    await w.db.flush()
    w.acted_as.add("P-MEMBER")
    return await outcome(
        lambda: ChatParticipantService(w.db).reserve(
            conversation_id=chat.id,
            organization_id=w.org_a.id,
            agent_ids=[first.id, second.id],
        ),
        refused_by="agents at most",
    )


@case("M-CHN-094")
async def _(w: World) -> Outcome:
    return await _reserve(w, limit=1)


@case("M-CHN-095")
async def _(w: World) -> Outcome:
    return await _reserve(w, limit=2)


@pytest.mark.parametrize("case_id", list(MATRIX))
async def test_channels_widgets_matrix(
    authz_world: World, case_id: str, record_property: Callable[[str, object], None]
) -> None:
    await authz_matrix.check(authz_world, MATRIX[case_id], SETUPS, record_property)


def test_every_setup_is_a_case_of_the_matrix() -> None:
    assert set(SETUPS) <= set(MATRIX), (
        f"setups with no case in channels_widgets.yaml: {sorted(set(SETUPS) - set(MATRIX))}"
    )
