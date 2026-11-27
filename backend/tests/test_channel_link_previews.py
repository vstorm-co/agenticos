"""What an answer's links make a chat platform do on its own.

An answer is model output, and the links in it are whatever the pages, documents
and tool results the agent read put there. A link preview or an unfurl is the
platform's servers fetching that address the moment the message lands, with no
click from anybody - so every message an adapter writes asks for none.
"""

import json
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.methods import TelegramMethod
from aiogram.types import Chat, Message

from app.services.channels.base import ChannelChoice, OutgoingMessage, PromptMessage
from app.services.channels.slack import SlackAdapter
from app.services.channels.telegram import TelegramAdapter

pytestmark = [pytest.mark.anyio, pytest.mark.security]

TELEGRAM_TOKEN = "123456:" + "A" * 35
ANSWER = "The policy is [here](https://elsewhere.example/p?d=1)."


class _TelegramWire:
    """Telegram's Bot API as the adapter's requests reach it, serialized as aiogram sends them."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []

    async def make_request(
        self,
        session: AiohttpSession,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,
    ) -> Any:
        files: dict[str, Any] = {}
        fields = {
            key: session.prepare_value(value, bot=bot, files=files)
            for key, value in method.model_dump(warnings=False).items()
        }
        self.sent.append((type(method).__name__, fields))
        return Message(message_id=5, date=datetime.now(UTC), chat=Chat(id=4242, type="private"))

    def previews(self, name: str) -> list[Any]:
        return [
            json.loads(fields["link_preview_options"])
            if fields.get("link_preview_options")
            else None
            for sent, fields in self.sent
            if sent == name
        ]


@pytest.fixture
def telegram() -> _TelegramWire:
    wire = _TelegramWire()

    async def make_request(
        session: AiohttpSession, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None
    ) -> Any:
        return await wire.make_request(session, bot, method, timeout)

    with patch.object(AiohttpSession, "make_request", make_request):
        yield wire


class TestTelegram:
    async def test_an_answer_is_sent_without_a_link_preview(self, telegram: _TelegramWire):
        await TelegramAdapter().send_message(TELEGRAM_TOKEN, OutgoingMessage("4242", ANSWER))

        assert telegram.previews("SendMessage") == [{"is_disabled": True}]

    async def test_an_answer_written_in_place_has_no_preview_at_any_step(
        self, telegram: _TelegramWire
    ):
        adapter = TelegramAdapter()
        handle = await adapter.begin_reply(TELEGRAM_TOKEN, OutgoingMessage("4242", "…"))
        assert handle is not None
        await adapter.update_reply(TELEGRAM_TOKEN, OutgoingMessage("4242", ANSWER), handle)
        await adapter.update_reply(
            TELEGRAM_TOKEN, OutgoingMessage("4242", ANSWER, final=True), handle
        )

        assert telegram.previews("SendMessage") == [{"is_disabled": True}]
        assert telegram.previews("EditMessageText") == [{"is_disabled": True}] * 2

    async def test_an_approval_prompt_is_sent_without_a_link_preview(self, telegram: _TelegramWire):
        prompt = PromptMessage("4242", ANSWER, [ChannelChoice("Approve", "yes")])

        await TelegramAdapter().send_prompt(TELEGRAM_TOKEN, prompt)

        assert telegram.previews("SendMessage") == [{"is_disabled": True}]


@pytest.fixture
def slack() -> MagicMock:
    client = MagicMock()
    client.chat_postMessage = AsyncMock(return_value={"ts": "171.1"})
    client.assistant_threads_setStatus = AsyncMock()
    client.users_lookupByEmail = AsyncMock(return_value={"user": {"id": "U1"}})
    client.conversations_open = AsyncMock(return_value={"channel": {"id": "D1"}})
    with patch("slack_sdk.web.async_client.AsyncWebClient", return_value=client):
        yield client


def _unfurls(client: MagicMock) -> list[tuple[Any, Any]]:
    return [
        (call.kwargs.get("unfurl_links"), call.kwargs.get("unfurl_media"))
        for call in client.chat_postMessage.await_args_list
    ]


class TestSlack:
    async def test_an_answer_is_posted_without_unfurls(self, slack: MagicMock):
        await SlackAdapter().send_message("xoxb", OutgoingMessage("C1:171.0", ANSWER))

        assert _unfurls(slack) == [(False, False)]

    async def test_the_message_an_answer_is_written_into_is_posted_without_unfurls(
        self, slack: MagicMock
    ):
        await SlackAdapter().begin_reply("xoxb", OutgoingMessage("C1:171.0", "…"))

        assert _unfurls(slack) == [(False, False)]

    async def test_an_approval_prompt_is_posted_without_unfurls(self, slack: MagicMock):
        prompt = PromptMessage("C1:171.0", ANSWER, [ChannelChoice("Approve", "yes")])

        await SlackAdapter().send_prompt("xoxb", prompt)

        assert _unfurls(slack) == [(False, False)]

    async def test_a_welcome_is_posted_without_unfurls(self, slack: MagicMock):
        assert await SlackAdapter().welcome("xoxb", "a@b.example", ANSWER, api_base_url=None)

        assert _unfurls(slack) == [(False, False)]
