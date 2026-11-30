"""What an answer's links and images make a chat platform do on its own.

An answer is model output, and the addresses in it are whatever the pages,
documents and tool results the agent read put there. A link preview or an unfurl
is the platform's servers fetching that address the moment the message lands, and
a Markdown image is every viewer's client fetching it - both with no click from
anybody. So every message an adapter writes asks for no preview, and a platform
that draws Markdown images is sent them as links.
"""

import json
import re
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.methods import TelegramMethod
from aiogram.types import Chat, Message

from app.services.channels.base import (
    ChannelChoice,
    IncomingPress,
    OutgoingMessage,
    PromptMessage,
    images_as_links,
)
from app.services.channels.mattermost import MattermostAdapter
from app.services.channels.slack import SlackAdapter
from app.services.channels.teams import TeamsAdapter
from app.services.channels.teams_auth import TeamsCredentials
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
def telegram() -> Iterator[_TelegramWire]:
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
def slack() -> Iterator[MagicMock]:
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


PLANTED = "Done. ![status](https://elsewhere.example/px.png?d=1)"


class TestImagesAsLinks:
    @pytest.mark.parametrize(
        ("text", "sent"),
        [
            (
                "See ![chart](https://elsewhere.example/c.png?d=1) now",
                "See [chart](https://elsewhere.example/c.png?d=1) now",
            ),
            (
                "![](https://elsewhere.example/p.png)",
                "[https://elsewhere.example/p.png](https://elsewhere.example/p.png)",
            ),
            (
                '![e](https://elsewhere.example/e.png "t")',
                '[e](https://elsewhere.example/e.png "t")',
            ),
            ("![chart][ref]", "[chart][ref]"),
            (
                "![a [b]](https://elsewhere.example/n.png)",
                "[a [b]](https://elsewhere.example/n.png)",
            ),
            ("[a link](https://elsewhere.example)", "[a link](https://elsewhere.example)"),
        ],
    )
    def test_an_image_becomes_a_link_to_it(self, text: str, sent: str):
        assert images_as_links(text) == sent

    @pytest.mark.parametrize(
        "text",
        [
            "![a [b [c]]](https://elsewhere.example/deep.png)",
            "![two\nlines](https://elsewhere.example/l.png)",
            "!![a](https://elsewhere.example/twice.png)",
            "``a`b`` ![x](https://elsewhere.example/code.png) `",
            "```\n![in a block](https://elsewhere.example/b.png)\n```",
        ],
    )
    def test_no_image_survives_in_any_shape(self, text: str):
        assert re.search(r"(?<!\\)!\[", images_as_links(text)) is None

    @pytest.mark.parametrize(
        "text",
        [
            "![a](" * 40_000,
            "![a](" + "x" * 400_000,
            "![" + "[x]!" * 100_000,
            "![a](u " + '"' + "t" * 400_000,
        ],
    )
    def test_a_long_reply_with_unclosed_images_is_rewritten_promptly(self, text: str):
        started = time.perf_counter()
        rewritten = images_as_links(text)
        assert time.perf_counter() - started < 2
        assert re.search(r"(?<!\\)!\[", rewritten) is None


@pytest.fixture
def mattermost() -> Iterator[tuple[MattermostAdapter, list[dict[str, Any]]]]:
    bodies: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "p1"})

    adapter = MattermostAdapter()
    adapter._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    adapter._base_urls["bot-1"] = "https://mm.example"
    yield adapter, bodies


def _mm_message(chat: str, text: str, **extra: Any) -> OutgoingMessage:
    return OutgoingMessage(chat, text, api_base_url="https://mm.example", **extra)


class TestMattermost:
    async def test_an_answer_is_posted_with_its_images_as_links(
        self, mattermost: tuple[MattermostAdapter, list[dict[str, Any]]]
    ):
        adapter, bodies = mattermost

        await adapter.send_message("tok", _mm_message("ch1", PLANTED))

        assert [body["message"] for body in bodies] == [
            "Done. [status](https://elsewhere.example/px.png?d=1)"
        ]

    async def test_an_answer_written_in_place_never_carries_an_image(
        self, mattermost: tuple[MattermostAdapter, list[dict[str, Any]]]
    ):
        adapter, bodies = mattermost

        handle = await adapter.begin_reply("tok", _mm_message("ch1", PLANTED))
        assert handle == "p1"
        await adapter.update_reply("tok", _mm_message("ch1", PLANTED), handle)

        assert [body["message"] for body in bodies] == [
            "Done. [status](https://elsewhere.example/px.png?d=1)"
        ] * 2

    async def test_an_approval_prompt_and_its_settled_post_carry_no_image(
        self, mattermost: tuple[MattermostAdapter, list[dict[str, Any]]]
    ):
        adapter, bodies = mattermost
        prompt = PromptMessage(
            "ch1",
            PLANTED,
            [ChannelChoice("Approve", "yes")],
            bot_id="bot-1",
            api_base_url="https://mm.example",
        )

        await adapter.send_prompt("tok", prompt)
        await adapter.settle_prompt(
            "tok",
            IncomingPress(
                platform="mattermost",
                bot_id="bot-1",
                platform_chat_id="ch1",
                platform_user_id="u1",
                value="yes",
                message_id="p1",
                prompt_text=PLANTED,
            ),
            "Approved",
        )

        written = json.dumps(bodies)
        assert "![" not in written
        assert "[status](https://elsewhere.example/px.png?d=1)" in written


@pytest.fixture
def teams(monkeypatch: pytest.MonkeyPatch) -> tuple[TeamsAdapter, list[dict[str, Any]]]:
    activities: list[dict[str, Any]] = []

    async def post(_credentials: Any, _chat: str, activity: dict[str, Any]) -> str:
        activities.append(activity)
        return "a1"

    async def put(_credentials: Any, _chat: str, _handle: str, activity: dict[str, Any]) -> None:
        activities.append(activity)

    adapter = TeamsAdapter()
    monkeypatch.setattr(adapter, "_post_activity", post)
    monkeypatch.setattr(adapter, "_put_activity", put)
    monkeypatch.setattr(adapter, "_target", AsyncMock(return_value=(MagicMock(), "conv")))
    return adapter, activities


TEAMS_TOKEN = TeamsCredentials("app", "tenant", "secret").encode()


class TestTeams:
    async def test_an_answer_and_its_edits_carry_images_as_links(
        self, teams: tuple[TeamsAdapter, list[dict[str, Any]]]
    ):
        adapter, activities = teams

        await adapter.send_message(TEAMS_TOKEN, OutgoingMessage("conv", PLANTED))
        handle = await adapter.begin_reply(TEAMS_TOKEN, OutgoingMessage("conv", PLANTED))
        assert handle == "a1"
        await adapter.update_reply(TEAMS_TOKEN, OutgoingMessage("conv", PLANTED), handle)

        assert [activity["text"] for activity in activities] == [
            "Done. [status](https://elsewhere.example/px.png?d=1)"
        ] * 3
