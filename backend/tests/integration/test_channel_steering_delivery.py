"""What a person adds to a chat app's turn stays in the conversation, once, under their name."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agents.capabilities.channel_tools import (
    ChannelDetails,
    ChannelDirectoryUnsupported,
    ChannelMember,
    ChannelPost,
)
from app.agents.capabilities.channel_tools._directory import HistoryPage
from app.agents.model_resolver import ModelRequestSpec
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.db.models.agent_exposure import AgentExposure
from app.db.models.agent_run import AgentRun
from app.db.models.channel_bot import ChannelBot
from app.db.models.channel_identity import ChannelIdentity
from app.db.models.conversation import Conversation, Message
from app.db.models.credential import ModelProfile
from app.schemas.conversation import MessageRead
from app.services import channels
from app.services.agent_registry import AgentRegistryService
from app.services.authz.types import Credential, Execution, Principal
from app.services.channel_bot import seal_bot_token
from app.services.channels.base import IncomingMessage, OutgoingMessage
from app.services.channels.ingress import queue_message
from app.services.channels.mattermost import MattermostAdapter
from app.services.channels.router import ChannelMessageRouter
from app.services.conversation import ConversationService
from tests.integration._keys import provider_key
from tests.integration.workflow_run_support import run_next_job, seed_member

pytestmark = pytest.mark.anyio

_START = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
ADDED = "Use the EU numbers, my address is ada@example.com"


class _Server(MattermostAdapter):
    """A Mattermost server with one thread, whose history is what was posted to it."""

    def __init__(self) -> None:
        super().__init__()
        self.posts: list[ChannelPost] = []

    def post(self, message: IncomingMessage) -> IncomingMessage:
        self.posts.append(
            ChannelPost(
                author=message.platform_user_id,
                author_id=message.platform_user_id,
                text=message.text,
                post_id=message.message_id,
                posted_at=_START + timedelta(minutes=len(self.posts)),
            )
        )
        return message

    async def send_message(self, bot_token: str, msg: OutgoingMessage) -> str | None:
        return uuid4().hex

    async def begin_reply(self, bot_token: str, msg: OutgoingMessage) -> str | None:
        # No live reply, so the model is asked for whole answers.
        return None

    async def channel_details(self, *args: Any, **kwargs: Any) -> ChannelDetails:
        raise ChannelDirectoryUnsupported("not here")

    async def channel_members(self, *args: Any, **kwargs: Any) -> tuple[ChannelMember, ...]:
        raise ChannelDirectoryUnsupported("not here")

    async def is_channel_member(self, *args: Any, **kwargs: Any) -> bool:
        return True

    async def channel_history_page(self, *args: Any, **kwargs: Any) -> HistoryPage:
        return HistoryPage(posts=tuple(self.posts), scanned=len(self.posts))

    async def thread_attachments(self, *args: Any, **kwargs: Any) -> list[Any]:
        return []


class _Chat:
    """An agent answering a bot, and the model it runs on."""

    def __init__(self, db: AsyncSession, engine: AsyncEngine, server: _Server) -> None:
        self.db = db
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)
        self.server = server
        self.bot_id: UUID
        self.member_id: UUID
        self.chat_type = "group"
        self.read: list[list[str]] = []
        """What a person said, as each model request carried it."""
        self.during_first: Callable[[], Awaitable[None]] | None = None
        self.asks_again = True

    async def open(self, *, private: bool) -> None:
        self.chat_type = "private" if private else "group"
        user, org = await seed_member(self.db)
        user.full_name = "Ada Member"
        self.member_id = user.id
        ctx = Principal(
            user_id=user.id,
            organization_id=org.id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        profile = ModelProfile(
            organization_id=org.id,
            label="Default",
            provider="openai",
            model="gpt-4.1",
            secret_id=await provider_key(self.db, org.id),
        )
        self.db.add(profile)
        await self.db.flush()
        registry = AgentRegistryService(self.db)
        agent = await registry.create(
            ctx,
            AgentSpec(
                name="Analyst",
                model_profile_id=profile.id,
                capabilities=[
                    CapabilityBindingSpec(id="planning"),
                    CapabilityBindingSpec(id="guardrails", config={"redact_pii_in": True}),
                ],
            ),
        )
        await registry.publish(ctx, agent.id)
        bot = ChannelBot(
            organization_id=org.id,
            platform="mattermost",
            name="Helper",
            token_encrypted=seal_bot_token("token", organization_id=org.id).ciphertext,
            api_base_url="https://chat.example.com",
        )
        self.db.add(bot)
        await self.db.flush()
        self.bot_id = bot.id
        self.db.add(
            AgentExposure(
                organization_id=org.id,
                agent_id=agent.id,
                surface="mattermost",
                channel_bot_id=bot.id,
                created_by_user_id=user.id,
                is_active=True,
            )
        )
        if private:
            self.db.add(
                ChannelIdentity(platform="mattermost", platform_user_id="ada", user_id=user.id)
            )
        await self.db.commit()

    def says(self, text: str) -> IncomingMessage:
        return self.server.post(
            IncomingMessage(
                platform="mattermost",
                bot_id=str(self.bot_id),
                platform_user_id="ada",
                platform_username="ada",
                platform_chat_id="room" if self.chat_type == "private" else "room:root",
                chat_type=self.chat_type,
                text=text,
                message_id=uuid4().hex,
                addressed=True,
            )
        )

    async def queue(self, message: IncomingMessage) -> None:
        async with self.sessions.begin() as db:
            bot = await db.get_one(ChannelBot, self.bot_id)
            await queue_message(db, bot, message)

    async def route(self, message: IncomingMessage) -> None:
        async with self.sessions() as db:
            await ChannelMessageRouter().route(message, db)
            await db.commit()

    async def respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.read.append(
            [
                str(part.content)
                for message in messages
                if isinstance(message, ModelRequest)
                for part in message.parts
                if isinstance(part, UserPromptPart)
            ]
        )
        if len(self.read) == 1:
            assert self.during_first is not None
            await self.during_first()
            if self.asks_again:
                return ModelResponse(parts=[ToolCallPart(tool_name="read_plan", args={})])
        return ModelResponse(parts=[TextPart("Here are the numbers.")])

    async def answers(self) -> list[Message]:
        async with self.sessions() as db:
            rows = await db.scalars(
                select(Message).where(Message.role == "assistant").order_by(Message.ordinal)
            )
            return list(rows)

    async def first_answer(self, *, for_model: bool = False) -> MessageRead:
        """As the console reads it, or as a model that reads the chat does."""
        async with self.sessions() as db:
            conversation = (await db.scalars(select(Conversation))).one()
            items, *_ = await ConversationService(db).transcript(
                conversation.id,
                organization_id=conversation.organization_id,
                include_tool_calls=True,
                for_model=for_model,
            )
            return MessageRead.model_validate(
                next(item for item in items if item.role == "assistant")
            )


@pytest.fixture
async def chat(db: AsyncSession, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> _Chat:
    server = _Server()
    monkeypatch.setitem(channels._adapters, "mattermost", server)
    opened = _Chat(db, engine, server)
    monkeypatch.setattr(ModelRequestSpec, "build", lambda self: FunctionModel(opened.respond))
    return opened


def _times_read(request: list[str], words: str) -> int:
    return sum(said.count(words) for said in request)


@pytest.mark.parametrize("private", [True, False], ids=["direct-message", "thread"])
@pytest.mark.parametrize("queued", [True, False], ids=["queued", "in-process"])
async def test_an_addition_is_kept_once_with_whoever_sent_it(
    chat: _Chat, private: bool, queued: bool
) -> None:
    await chat.open(private=private)
    adding: list[asyncio.Task[None]] = []

    async def add() -> None:
        message = chat.says(ADDED)
        if queued:
            await chat.queue(message)
            return
        adding.append(asyncio.create_task(chat.route(message)))
        await asyncio.sleep(0.2)

    async def send(message: IncomingMessage) -> None:
        if queued:
            await chat.queue(message)
            assert await run_next_job(chat.sessions, pool="agent")
        else:
            await chat.route(message)

    chat.during_first = add
    await send(chat.says("Write a forecast"))
    await asyncio.gather(*adding)

    [answer] = await chat.answers()
    assert answer.parts is not None
    assert [part["type"] for part in answer.parts] == ["tool", "steer", "text"]
    kept = str(answer.parts[1]["text"])
    assert kept.startswith("Use the EU numbers, my address is ")
    assert "ada@example.com" not in kept
    assert _times_read(chat.read[1], kept) == 1

    [by] = (await chat.first_answer()).steered_by or []
    if private:
        assert by.sender is not None and by.sender.name == "Ada Member"
        assert by.author is None
    else:
        assert by.sender is None and by.author is not None
        assert (by.author.platform, by.author.username) == ("mattermost", "ada")
        # Its owner typed that name, so a model is not handed it.
        [unnamed] = (await chat.first_answer(for_model=True)).steered_by or []
        assert unnamed.author is None

    await send(chat.says("And the next quarter?"))
    assert len(chat.read) == 3
    assert _times_read(chat.read[2], "Use the EU numbers") == 1


async def test_an_addition_no_request_carried_is_a_turn_of_its_own(chat: _Chat) -> None:
    await chat.open(private=False)
    chat.asks_again = False
    chat.during_first = lambda: chat.queue(chat.says(ADDED))
    await chat.queue(chat.says("Write a forecast"))
    assert await run_next_job(chat.sessions, pool="agent")

    [answer] = await chat.answers()
    assert not any(part["type"] == "steer" for part in answer.parts or [])

    assert await run_next_job(chat.sessions, pool="agent")
    assert not await run_next_job(chat.sessions, pool="agent")
    async with chat.sessions() as db:
        assert len((await db.scalars(select(AgentRun.id))).all()) == 2
    assert len(chat.read) == 2
    assert _times_read(chat.read[1], "Use the EU numbers") == 1
