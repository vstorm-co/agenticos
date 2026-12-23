"""Explicit cross-channel grants are live, tenant scoped and separate from inbound tools."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities.channel_actions._contract import CROSS_CHANNEL_PLATFORMS, TOOLS
from app.agents.capabilities.channel_actions._toolset import build_channel_actions
from app.agents.capabilities.channel_tools._directory import (
    ChannelDestination,
    ChannelListPage,
    ChannelPost,
    ChannelSummary,
    HistoryPage,
)
from app.agents.deps import AgentDeps
from app.agents.spec import AgentSpec
from app.core.exceptions import AuthorizationError, BadRequestError, ExternalServiceError
from app.db.models.agent_exposure import AgentExposure
from app.db.models.channel_bot import ChannelBot
from app.services.authz.types import Credential, Execution, Principal
from app.services.channel_actions import (
    ChannelActionService,
    grant_fingerprint,
    granted_connections,
    with_actions,
)
from app.services.channels.matrix_protocol import room_key

pytestmark = pytest.mark.anyio


@pytest.fixture
def setup():
    db = AsyncMock(spec=AsyncSession)
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
        account_is_app_admin=False,
    )
    agent_id = uuid4()
    bot = ChannelBot(
        id=uuid4(),
        organization_id=ctx.organization_id,
        name="Reports",
        platform="mattermost",
        is_active=True,
        authorization_generation=uuid4(),
        api_base_url="https://messages.example",
    )
    exposure = AgentExposure(
        id=uuid4(),
        organization_id=ctx.organization_id,
        agent_id=agent_id,
        channel_bot_id=bot.id,
        surface="mattermost",
        is_active=True,
        tools=list(TOOLS),
    )
    adapter = MagicMock(platform="mattermost")
    adapter.joined_channels = AsyncMock(
        return_value=ChannelListPage((ChannelSummary("room", "Reports"),), "next")
    )
    adapter.require_joined_channel = AsyncMock()
    adapter.require_channel_thread = AsyncMock()
    adapter.send_message = AsyncMock()
    adapter.channel_history_page = AsyncMock(
        return_value=HistoryPage((ChannelPost("Alice", "Evidence"),), 1)
    )

    @asynccontextmanager
    async def context() -> AsyncIterator[AsyncSession]:
        yield db

    with (
        patch("app.services.channel_actions.get_db_context", context),
        patch(
            "app.services.channel_actions.member_repo.get_active",
            AsyncMock(return_value=MagicMock(role="owner")),
        ) as member,
        patch("app.services.channel_actions.AgentRegistryService.get", AsyncMock()) as agent,
        patch(
            "app.services.channel_actions.agent_exposure_repo.list_for_agent",
            AsyncMock(return_value=[exposure]),
        ) as bindings,
        patch(
            "app.services.channel_actions.channel_bot_repo.get_for_org", AsyncMock(return_value=bot)
        ),
        patch("app.services.channel_actions.get_adapter", return_value=adapter),
        patch("app.services.channel_actions.unseal_bot_token", return_value="private-token"),
    ):
        yield (db, ctx, agent_id, bot, exposure, adapter, member, agent, bindings)


@pytest.mark.security
async def test_grants_are_opt_in_and_rechecked_after_revocation(setup):
    db, ctx, agent_id, bot, exposure, adapter, *_ = setup
    service = ChannelActionService(ctx, agent_id)
    assert await service.tools(db) == TOOLS
    listing = json.loads(await service.connections())
    assert listing["connections"][0]["bot_id"] == str(bot.id) and "private-token" not in json.dumps(
        listing
    )
    await service.send(bot.id, "room", text="Requested report", thread_id="root")
    adapter.require_joined_channel.assert_awaited_once()
    adapter.require_channel_thread.assert_awaited_once()
    assert adapter.send_message.await_args.args[1].platform_chat_id == "room:root"
    exposure.tools = ["find_chat_channels"]
    with pytest.raises(AuthorizationError):
        await service.send(bot.id, "room", text="No longer authorized", thread_id=None)
    assert adapter.send_message.await_count == 1
    assert await service.tools(db) == {"list_chat_connections", "find_chat_channels"}


@pytest.mark.security
@pytest.mark.parametrize(
    "changed", ["bot_off", "binding_off", "other_platform", "no_tools", "wrong_bot"]
)
async def test_inactive_or_mismatched_bindings_grant_nothing(setup, changed):
    db, ctx, agent_id, bot, exposure, adapter, *_ = setup
    if changed == "bot_off":
        bot.is_active = False
    if changed == "binding_off":
        exposure.is_active = False
    if changed == "other_platform":
        exposure.surface = "telegram"
    if changed == "no_tools":
        exposure.tools = []
    if changed == "wrong_bot":
        bot.platform = "slack"
    assert (
        await granted_connections(db, organization_id=ctx.organization_id, agent_id=agent_id) == {}
    )
    assert await ChannelActionService(ctx, agent_id).tools(db) == frozenset()
    adapter.send_message.assert_not_awaited()


@pytest.mark.security
async def test_routine_tools_are_limited_to_the_exact_reviewed_connection_grants(setup):
    db, ctx, agent_id, bot, exposure, *_ = setup
    service = ChannelActionService(ctx, agent_id)
    reviewed = {exposure.id: grant_fingerprint(exposure, bot)}
    assert await service.tools(db, reviewed=reviewed) == TOOLS
    bot.authorization_generation = uuid4()
    assert not await service.tools(db, reviewed=reviewed)
    assert not await service.tools(db, reviewed={})


@pytest.mark.security
@pytest.mark.parametrize("who", ["anonymous", "fallback", "removed", "no_agent_access"])
async def test_an_unidentified_or_revoked_actor_never_reaches_the_bot(setup, who):
    _, ctx, agent_id, bot, _, adapter, member, agent, _ = setup
    if who == "anonymous":
        ctx = Principal(
            user_id=None,
            organization_id=ctx.organization_id,
            active_member_role="viewer",
            credential=Credential.SESSION,
            execution=Execution.REQUEST,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            account_is_app_admin=False,
        )
    if who == "fallback":
        ctx = Principal(
            user_id=ctx.user_id,
            organization_id=ctx.organization_id,
            active_member_role="owner",
            subject_is_publisher_fallback=True,
            credential=Credential.SESSION,
            execution=Execution.REQUEST,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            account_is_app_admin=False,
        )
    if who == "removed":
        member.return_value = None
    if who == "no_agent_access":
        agent.side_effect = AuthorizationError()
    with pytest.raises(AuthorizationError):
        await ChannelActionService(ctx, agent_id).send(
            bot.id, "room", text="Do not send", thread_id=None
        )
    adapter.send_message.assert_not_awaited()


async def test_lookup_pages_and_message_filters_remain_bounded(setup):
    _, ctx, agent_id, bot, _, adapter, *_ = setup
    service = ChannelActionService(ctx, agent_id)
    assert json.loads(await service.find(bot.id, "reports", 20, None))["next_cursor"] == "next"
    page = await service.read(
        bot.id,
        "room",
        thread_id=None,
        query="Evidence",
        after=None,
        before=None,
        author_id="alice",
        cursor=None,
        limit=20,
    )
    assert page.posts[0].text == "Evidence"
    assert adapter.channel_history_page.await_args.kwargs["filters"].author_id == "alice"
    assert adapter.channel_history_page.await_args.kwargs["thread_id"] is None


@pytest.mark.security
@pytest.mark.parametrize(
    "channel,thread,text",
    [
        ("../other", None, "report"),
        ("room", "wrong/root", "report"),
        ("room", None, ""),
        ("room", None, "x" * 12001),
    ],
)
async def test_malformed_destinations_and_unbounded_messages_are_refused(
    setup, channel, thread, text
):
    _, ctx, agent_id, bot, _, adapter, *_ = setup
    with pytest.raises(BadRequestError):
        await ChannelActionService(ctx, agent_id).send(bot.id, channel, text=text, thread_id=thread)
    adapter.send_message.assert_not_awaited()


async def test_provider_failures_are_explicit_and_an_uncertain_send_is_not_retried(setup):
    _, ctx, agent_id, bot, _, adapter, *_ = setup
    service = ChannelActionService(ctx, agent_id)
    adapter.send_message.side_effect = httpx.ReadTimeout("sensitive provider URL")
    with pytest.raises(ExternalServiceError, match="Check the destination") as found:
        await service.send(bot.id, "room", text="report", thread_id=None)
    assert "sensitive" not in found.value.message
    assert adapter.send_message.await_count == 1
    adapter.joined_channels.side_effect = httpx.ReadTimeout("sensitive")
    with pytest.raises(ExternalServiceError, match="not an empty result"):
        await service.find(bot.id, "report", 10, None)
    adapter.require_joined_channel.side_effect = httpx.ReadTimeout("sensitive")
    with pytest.raises(ExternalServiceError, match="no messages were read"):
        await service.read(
            bot.id,
            "room",
            thread_id=None,
            query="",
            after=None,
            before=None,
            author_id=None,
            cursor=None,
            limit=20,
        )


def test_runtime_bindings_do_not_mutate_the_published_spec():
    spec = AgentSpec(name="Example")
    changed = with_actions(spec, frozenset({"find_chat_channels"}), ask_before_sending=True)
    assert all(binding.id != "channel_actions" for binding in spec.capabilities)
    assert changed.capabilities[-1].config == {"tools": ["find_chat_channels"]}
    assert (
        with_actions(changed, frozenset(), ask_before_sending=True).capabilities
        == spec.capabilities
    )


@pytest.mark.security
def test_sending_a_chat_message_asks_in_a_chat_run():
    """A message the agent posts to a channel goes to people outside this conversation, so
    in a run somebody is in it waits for them; finding a channel does not."""
    from app.agents.capabilities import load_builtins
    from app.agents.capabilities.approval import approval_required_tools

    load_builtins()
    granted = frozenset({"find_chat_channels", "send_chat_message"})
    asked = approval_required_tools(
        with_actions(AgentSpec(name="Example"), granted, ask_before_sending=True)
    )
    reviewed = approval_required_tools(
        with_actions(AgentSpec(name="Example"), granted, ask_before_sending=False)
    )
    assert "send_chat_message" in asked and "find_chat_channels" not in asked
    assert "send_chat_message" not in reviewed


async def test_real_tool_contract_excerpts_results_and_clamps_requests():
    port = MagicMock()
    port.read = AsyncMock(
        return_value=HistoryPage((ChannelPost("Alice", "x" * 1000),), 100, "cursor")
    )
    port.find = AsyncMock(return_value='{"channels":[],"next_cursor":"older"}')
    port.send = AsyncMock(return_value="accepted")
    port.connections = AsyncMock(return_value="[]")
    tools = build_channel_actions(port, TOOLS)
    context = RunContext(deps=AgentDeps(), model=TestModel(), usage=RunUsage())
    built = await tools.get_tools(context)
    assert set(built) == TOOLS
    bot_id = str(uuid4())
    result = await tools.call_tool(
        "read_chat_messages",
        {"bot_id": bot_id, "channel_id": "room", "limit": 9999},
        context,
        built["read_chat_messages"],
    )
    assert len(result) < 700 and '"next_cursor": "cursor"' in result
    assert port.read.await_args.kwargs["limit"] == 100
    await tools.call_tool(
        "find_chat_channels",
        {"bot_id": bot_id, "limit": 9999},
        context,
        built["find_chat_channels"],
    )
    assert port.find.await_args.args[2] == 100
    for name, args in [
        ("list_chat_connections", {}),
        ("send_chat_message", {"bot_id": bot_id, "channel_id": "room", "text": "report"}),
    ]:
        await tools.call_tool(name, args, context, built[name])


@pytest.mark.parametrize("platform", ["telegram", "discord", "imessage"])
@pytest.mark.security
async def test_reaction_only_platforms_cannot_inherit_cross_channel_grants(setup, platform):
    from app.agents.capabilities.channel_tools._directory import ChannelDestination

    db, ctx, agent_id, bot, exposure, adapter, *_ = setup
    bot.platform = exposure.surface = platform
    adapter.react_to_message = AsyncMock()
    destination = ChannelDestination(
        bot_id=bot.id, platform_chat_id="room", private_chat=False, message_id="question"
    )
    service = ChannelActionService(ctx, agent_id, destination=destination)
    assert await service.tools(db) == {"list_chat_connections", "react_to_chat_message"}
    with pytest.raises(AuthorizationError):
        await service.send(bot.id, "room", text="Not granted on this transport", thread_id=None)
    receipt = json.loads(
        await service.react(bot.id, "room", "question", ["heart"], reaction_only=True)
    )
    assert receipt["applied"] == ["heart"] and receipt["reaction_only"]
    adapter.require_joined_channel.assert_not_awaited()
    with pytest.raises(AuthorizationError):
        await service.react(bot.id, "another-room", "question", ["heart"], reaction_only=True)
    with pytest.raises(AuthorizationError):
        await service.react(bot.id, "room", "another-message", ["heart"], reaction_only=True)
    assert adapter.react_to_message.await_count == 1


@pytest.mark.parametrize("platform", ["teams", "sms", "email"])
async def test_no_unimplemented_reaction_or_cross_channel_tools_are_injected(setup, platform):
    db, ctx, agent_id, bot, exposure, *_ = setup
    bot.platform = exposure.surface = platform
    service = ChannelActionService(ctx, agent_id)
    assert await service.tools(db) == frozenset()
    assert json.loads(await service.connections())["connections"] == []


@pytest.mark.parametrize("platform", ["telegram", "imessage"])
async def test_single_reaction_platform_refuses_multiple_before_any_effect(setup, platform):
    from app.agents.capabilities.channel_tools._directory import ChannelDestination

    _, ctx, agent_id, bot, exposure, adapter, *_ = setup
    bot.platform = exposure.surface = platform
    adapter.react_to_message = AsyncMock()
    service = ChannelActionService(
        ctx,
        agent_id,
        destination=ChannelDestination(
            bot_id=bot.id, platform_chat_id="room", private_chat=False, message_id="question"
        ),
    )
    with pytest.raises(BadRequestError, match="one bot reaction"):
        await service.react(bot.id, "room", "question", ["heart", "thumbsup"], reaction_only=True)
    adapter.react_to_message.assert_not_awaited()


async def test_multiple_reactions_are_deduplicated_and_partial_failure_is_explicit(setup):
    _, ctx, agent_id, bot, _, adapter, *_ = setup
    adapter.react_to_message = AsyncMock(side_effect=[None, httpx.ReadTimeout("unconfirmed")])
    receipt = json.loads(
        await ChannelActionService(ctx, agent_id).react(
            bot.id, "room", "question", ["heart", "heart", "thumbsup", "tada"], reaction_only=True
        )
    )
    assert receipt["applied"] == ["heart"]
    assert receipt["failed"] == ["thumbsup"]
    assert receipt["not_attempted"] == ["tada"]
    assert not receipt["reaction_only"]
    assert adapter.react_to_message.await_count == 2


@pytest.mark.security
async def test_current_thread_is_disclosed_and_oversized_lookups_are_refused(setup):
    from app.agents.capabilities.channel_tools._directory import ChannelDestination

    _, ctx, agent_id, bot, _, adapter, *_ = setup
    service = ChannelActionService(
        ctx,
        agent_id,
        destination=ChannelDestination(
            bot_id=bot.id, platform_chat_id="room:thread", private_chat=False, message_id="question"
        ),
    )
    current = json.loads(await service.connections())["current_conversation"]
    assert current == {
        "bot_id": str(bot.id),
        "channel_id": "room",
        "thread_id": "thread",
        "message_id": "question",
    }
    for query, cursor in (("x" * 201, None), ("ok", "x" * 4097)):
        with pytest.raises(BadRequestError):
            await service.find(bot.id, query, 10, cursor)
    adapter.joined_channels.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize(
    "message_id,emojis", [("../message", ["heart"]), ("message", []), ("message", ["bad:emoji"])]
)
async def test_invalid_reactions_never_reach_the_provider(setup, message_id, emojis):
    _, ctx, agent_id, bot, _, adapter, *_ = setup
    adapter.react_to_message = AsyncMock()
    with pytest.raises(BadRequestError):
        await ChannelActionService(ctx, agent_id).react(
            bot.id, "room", message_id, emojis, reaction_only=True
        )
    adapter.react_to_message.assert_not_awaited()


@pytest.mark.security
async def test_an_unlinked_sender_can_only_react_as_the_bot_to_the_admitted_message(setup):
    from dataclasses import replace

    from app.agents.capabilities.channel_tools._directory import ChannelDestination

    db, ctx, agent_id, bot, exposure, adapter, *_ = setup
    ctx = replace(ctx, subject_is_publisher_fallback=True)
    destination = ChannelDestination(
        bot_id=bot.id, platform_chat_id="room:root", private_chat=False, message_id="incoming"
    )
    service = ChannelActionService(ctx, agent_id, destination=destination)
    assert await service.tools(db) == {"list_chat_connections", "react_to_chat_message"}
    listing = json.loads(await service.connections())
    assert listing["connections"][0]["tools"] == ["react_to_chat_message"]
    assert listing["connections"][0]["reaction_scope"] == "current_channel_history"
    assert listing["current_conversation"]["message_id"] == "incoming"
    adapter.react_to_message = AsyncMock()
    receipt = json.loads(
        await service.react(bot.id, "room", "incoming", ["heart", "tada"], reaction_only=True)
    )
    assert receipt["applied"] == ["heart", "tada"] and receipt["reaction_only"]
    assert adapter.react_to_message.await_count == 2
    adapter.require_joined_channel.assert_not_awaited()
    for channel, message in [("another-room", "incoming"), ("room", "another-post")]:
        with pytest.raises(AuthorizationError):
            await service.react(bot.id, channel, message, ["heart"], reaction_only=True)
    with pytest.raises(AuthorizationError):
        await service.read(
            bot.id,
            "room",
            thread_id=None,
            query="",
            after=None,
            before=None,
            author_id=None,
            cursor=None,
            limit=20,
        )
    with pytest.raises(AuthorizationError):
        await service.send(bot.id, "room", text="Do not borrow publisher authority", thread_id=None)
    assert adapter.react_to_message.await_count == 2
    exposure.tools = []
    with pytest.raises(AuthorizationError):
        await service.react(bot.id, "room", "incoming", ["heart"], reaction_only=True)


@pytest.mark.security
async def test_an_unlinked_sender_with_no_admitted_message_gets_no_reaction_tool(setup):
    from dataclasses import replace

    from app.agents.capabilities.channel_tools._directory import ChannelDestination

    db, ctx, agent_id, bot, *_ = setup
    ctx = replace(ctx, subject_is_publisher_fallback=True)
    for destination in [
        None,
        ChannelDestination(bot_id=bot.id, platform_chat_id="room", private_chat=False),
        ChannelDestination(
            bot_id=uuid4(), platform_chat_id="room", private_chat=False, message_id="incoming"
        ),
    ]:
        service = ChannelActionService(ctx, agent_id, destination=destination)
        assert not await service.tools(db)
        assert json.loads(await service.connections())["connections"] == []


@pytest.mark.parametrize(
    ("name", "method", "unsupported"),
    [
        ("list_chat_connections", "connections", False),
        *[
            (name, method, unsupported)
            for name, method in [
                ("find_chat_channels", "find"),
                ("read_chat_messages", "read"),
                ("send_chat_message", "send"),
                ("react_to_chat_message", "react"),
            ]
            for unsupported in [False, True]
        ],
    ],
)
async def test_tool_refusals_remain_a_clear_result_not_a_broken_turn(name, method, unsupported):
    from app.agents.capabilities.channel_tools._directory import ChannelDirectoryUnsupported

    port = MagicMock()
    error = (
        ChannelDirectoryUnsupported("Not supported")
        if unsupported
        else AuthorizationError(message="Access removed")
    )
    setattr(port, method, AsyncMock(side_effect=error))
    tools = build_channel_actions(port, TOOLS)
    context = RunContext(deps=AgentDeps(), model=TestModel(), usage=RunUsage())
    built = await tools.get_tools(context)
    args = {"bot_id": str(uuid4()), "channel_id": "room"}
    if method == "connections":
        args = {}
    if method == "find":
        args.pop("channel_id")
    if method == "send":
        args["text"] = "Report"
    if method == "react":
        args.update(message_id="incoming", emojis=["heart"])
    result = await tools.call_tool(name, args, context, built[name])
    assert result == ("Not supported" if unsupported else "Access removed")


async def test_invalid_history_bounds_are_explained_without_retrying_the_adapter():
    from pydantic import ValidationError

    from app.agents.capabilities.channel_tools._directory import HistoryQuery

    with pytest.raises(ValidationError) as caught:
        HistoryQuery(after="not a date")
    port = MagicMock(read=AsyncMock(side_effect=caught.value))
    tools = build_channel_actions(port, ["read_chat_messages"])
    context = RunContext(deps=AgentDeps(), model=TestModel(), usage=RunUsage())
    built = await tools.get_tools(context)
    result = await tools.call_tool(
        "read_chat_messages",
        {"bot_id": str(uuid4()), "channel_id": "room"},
        context,
        built["read_chat_messages"],
    )
    assert "valid date bounds" in result
    port.read.assert_awaited_once()


def test_a_runtime_channel_binding_without_a_port_or_a_grant_exposes_nothing():
    from app.agents.capabilities import CapabilityBinding, CapabilityBuildContext, get
    from app.agents.capabilities.channel_actions import ChannelActionsConfig

    definition = get("channel_actions")
    binding = CapabilityBinding(capability_id="channel_actions")
    assert definition.builder(CapabilityBuildContext(binding=binding, config=None)) is None
    assert (
        definition.builder(
            CapabilityBuildContext(
                binding=binding,
                config=ChannelActionsConfig(),
                resources={"channel_actions": MagicMock()},
            )
        )
        is None
    )
    assert build_channel_actions(MagicMock(), []).tools == {}


@pytest.mark.security
async def test_an_unlinked_sender_can_react_to_older_messages_only_after_reading_the_bound_channel(
    setup,
):
    from dataclasses import replace

    from app.agents.capabilities.channel_tools._directory import HistoryQuery
    from app.services.channels.directory import BoundChannelDirectory

    _, ctx, agent_id, bot, _, adapter, *_ = setup
    ctx = replace(ctx, subject_is_publisher_fallback=True)
    directory = BoundChannelDirectory(
        adapter=adapter,
        bot_token="private-token",
        channel_id="room",
        thread_id="root",
        bot_id=bot.id,
        message_id="incoming",
    )
    service = ChannelActionService(
        ctx, agent_id, destination=directory.destination, current_directory=directory
    )
    adapter.react_to_message = AsyncMock()
    with pytest.raises(AuthorizationError):
        await service.react(bot.id, "room", "older", ["heart"], reaction_only=False)
    adapter.channel_history = AsyncMock(
        return_value=[
            ChannelPost("Alice", "Good idea", post_id="older"),
            ChannelPost("Bob", "No platform id"),
        ]
    )
    await directory.history(limit=30)
    adapter.channel_history_page.return_value = HistoryPage(
        (ChannelPost("Bob", "Another idea", post_id="older2"),), 1
    )
    await directory.history_page(limit=30, scope="thread", filters=HistoryQuery())
    assert directory.reaction_message_ids == {"older", "older2"}
    for message in ["older", "older2"]:
        receipt = json.loads(
            await service.react(bot.id, "room", message, ["heart"], reaction_only=False)
        )
        assert receipt["applied"] == ["heart"]
    with pytest.raises(AuthorizationError):
        await service.react(bot.id, "another-room", "older", ["heart"], reaction_only=False)
    assert adapter.react_to_message.await_count == 2
    port = MagicMock()
    port.read = AsyncMock(
        return_value=HistoryPage((ChannelPost("Alice", "Good idea", post_id="older"),), 1)
    )
    tools = build_channel_actions(port, ["read_chat_messages"])
    context = RunContext(deps=AgentDeps(), model=TestModel(), usage=RunUsage())
    built = await tools.get_tools(context)
    result = await tools.call_tool(
        "read_chat_messages",
        {"bot_id": str(bot.id), "channel_id": "room"},
        context,
        built["read_chat_messages"],
    )
    assert "message_id=older" in result


@pytest.mark.parametrize("platform", sorted(CROSS_CHANNEL_PLATFORMS))
def test_every_cross_channel_platform_implements_the_directory_it_needs(platform):
    """Offering find, read and send on an adapter that refuses them is a broken grant."""
    from app.services.channels.base import ChannelAdapter
    from app.services.channels.matrix import MatrixAdapter
    from app.services.channels.mattermost import MattermostAdapter
    from app.services.channels.slack import SlackAdapter

    adapter = {"mattermost": MattermostAdapter, "slack": SlackAdapter, "matrix": MatrixAdapter}[
        platform
    ]
    for method in (
        "joined_channels",
        "require_joined_channel",
        "require_channel_thread",
        "channel_history_page",
    ):
        assert getattr(adapter, method) is not getattr(ChannelAdapter, method), method


MATRIX_ROOM = "!report%3Aexample.org|s=" + "a" * 64


@pytest.fixture
def matrix(setup):
    db, ctx, agent_id, bot, exposure, adapter, *_ = setup
    bot.platform = exposure.surface = adapter.platform = "matrix"
    adapter.react_to_message = AsyncMock()
    return (db, ctx, agent_id, bot, adapter)


async def test_a_matrix_binding_grants_every_action_on_its_native_ids(matrix):
    db, ctx, agent_id, bot, adapter = matrix
    service = ChannelActionService(ctx, agent_id)
    assert await service.tools(db) == TOOLS
    await service.send(bot.id, MATRIX_ROOM, text="Daily report", thread_id="$root")
    assert adapter.send_message.await_args.args[1].platform_chat_id == f"{MATRIX_ROOM}:$root"
    adapter.require_channel_thread.assert_awaited_once()
    await service.read(
        bot.id,
        MATRIX_ROOM,
        thread_id=None,
        query="",
        after=None,
        before=None,
        author_id="@ada:example.org",
        cursor=None,
        limit=20,
    )
    receipt = json.loads(
        await service.react(bot.id, MATRIX_ROOM, "$Ev3nt_id-1", ["heart"], reaction_only=True)
    )
    assert receipt["applied"] == ["heart"]
    assert adapter.require_joined_channel.await_count == 3


async def test_matrix_checks_every_emoji_before_starting_the_batch(matrix) -> None:
    _, ctx, agent_id, bot, adapter = matrix
    with pytest.raises(BadRequestError, match="standard emoji"):
        await ChannelActionService(ctx, agent_id).react(
            bot.id, MATRIX_ROOM, "$message", ["heart", "wave"], reaction_only=False
        )
    adapter.react_to_message.assert_not_awaited()


async def test_matrix_can_react_to_the_verified_current_private_message(matrix) -> None:
    _, ctx, agent_id, bot, adapter = matrix
    channel = room_key(
        "!dm:example.org",
        server_url="https://matrix.example.org",
        private_recipient="@ada:example.org",
    )
    destination = ChannelDestination(
        bot_id=bot.id, platform_chat_id=channel, message_id="$message", private_chat=True
    )
    receipt = json.loads(
        await ChannelActionService(ctx, agent_id, destination=destination).react(
            bot.id, channel, "$message", ["heart"], reaction_only=False
        )
    )
    assert receipt["applied"] == ["heart"]
    adapter.require_joined_channel.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize(
    "channel,thread",
    [
        ("!report:example.org", None),
        ("room", None),
        (MATRIX_ROOM + "|x=1", None),
        (MATRIX_ROOM, "root"),
    ],
)
async def test_malformed_matrix_destinations_never_reach_the_homeserver(matrix, channel, thread):
    _, ctx, agent_id, bot, adapter = matrix
    service = ChannelActionService(ctx, agent_id)
    with pytest.raises(BadRequestError):
        await service.send(bot.id, channel, text="report", thread_id=thread)
    with pytest.raises(BadRequestError):
        await service.react(bot.id, MATRIX_ROOM, "question", ["heart"], reaction_only=True)
    adapter.send_message.assert_not_awaited()
    adapter.react_to_message.assert_not_awaited()
    adapter.require_joined_channel.assert_not_awaited()
