"""Zalo over the Bot API: what is read, what is sent, and that the token stays unseen."""

import json
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import httpx2
import logfire
import pytest
from fastapi import HTTPException
from logfire.testing import CaptureLogfire
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from pydantic import ValidationError

from app.api.routes.v1 import zalo_webhook as route
from app.core.config import settings
from app.core.exceptions import BadRequestError, ExternalServiceError
from app.core.vault import VaultScope, seal, unseal
from app.db.models.channel_bot import ChannelBot
from app.schemas.channel_bot import ChannelBotCreate, ChannelBotUpdate
from app.services.channel_bot import ChannelBotService
from app.services.channels import sms_prompts
from app.services.channels.base import (
    ChannelChoice,
    IncomingAttachment,
    IncomingPress,
    OutgoingAttachment,
    OutgoingMessage,
    PromptMessage,
)
from app.services.channels.exceptions import ChannelNotConfigured
from app.services.channels.zalo import MAX_PHOTO_BYTES, ZaloAdapter, ZaloApiError
from app.services.channels.zalo_format import MAX_TEXT_UNITS, to_messages, to_zalo

pytestmark = pytest.mark.anyio

TOKEN = "12345689:abc-xyz"
SECRET = "s" * 32
CHAT = "6ede9afa66b88fe6d6a9"


class _Zalo:
    """The Bot API, recording each request as it goes on the wire."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.answer: Callable[[httpx.Request], httpx.Response] = lambda _request: httpx.Response(
            200, json={"ok": True, "result": {}}
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(
            httpx.Request(
                request.method, request.url, headers=request.headers, content=request.read()
            )
        )
        return self.answer(request)

    def refuse(self, code: int) -> None:
        self.answer = lambda _request: httpx.Response(200, json={"ok": False, "error_code": code})

    @property
    def methods(self) -> list[str]:
        return [request.url.path.rpartition("/")[2] for request in self.requests]

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(request.content) for request in self.requests]


@pytest.fixture
def zalo() -> _Zalo:
    return _Zalo()


@pytest.fixture
def adapter(zalo: _Zalo) -> ZaloAdapter:
    return ZaloAdapter(httpx.MockTransport(zalo))


def _event(**message: Any) -> dict[str, Any]:
    return {
        "event_name": "message.text.received",
        "message": {
            "message_id": "2d758cb5e222177a4e35",
            "date": 1750316131602,
            "from": {"id": CHAT, "display_name": "Ted", "is_bot": False},
            "chat": {"id": CHAT, "chat_type": "PRIVATE"},
            **message,
        },
    }


def _out(text: str = "", **fields: Any) -> OutgoingMessage:
    return OutgoingMessage(platform_chat_id=CHAT, text=text, **fields)


class TestReadingAnEvent:
    def test_a_text_message(self, adapter: ZaloAdapter) -> None:
        incoming = adapter.parse_incoming(_event(text="Xin chào"), "bot")
        assert incoming is not None
        assert (incoming.platform, incoming.text) == ("zalo", "Xin chào")
        assert incoming.platform_user_id == incoming.platform_chat_id == CHAT
        assert incoming.chat_type == "private" and incoming.addressed
        assert incoming.platform_display_name == "Ted"
        assert incoming.message_id == "2d758cb5e222177a4e35"
        assert incoming.sent_at == datetime.fromtimestamp(1750316131.602, UTC)

    def test_a_message_without_a_date_has_no_time(self, adapter: ZaloAdapter) -> None:
        incoming = adapter.parse_incoming(_event(text="a", date=None), "bot")
        assert incoming is not None and incoming.sent_at is None

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"event_name": "webhook.test"},
            _event(text="x", chat={"id": "g", "chat_type": "GROUP"}),
            _event(text="x", **{"from": {"id": "b", "is_bot": True}}),
            _event(text="x", chat={"id": "a:b", "chat_type": "PRIVATE"}),
            _event(sticker="abc"),
            _event(text="  "),
        ],
    )
    def test_what_starts_no_turn(self, adapter: ZaloAdapter, payload: dict[str, Any]) -> None:
        assert adapter.parse_incoming(payload, "bot") is None

    def test_a_link_is_added_once(self, adapter: ZaloAdapter) -> None:
        url = "https://example.com/a"
        for text, expected in [("", url), ("Xem", f"Xem\n{url}"), (f"Xem {url}", f"Xem {url}")]:
            incoming = adapter.parse_incoming(_event(text=text, link_url=url), "bot")
            assert incoming is not None and incoming.text == expected

    @pytest.mark.parametrize(
        ("fields", "name", "kind"),
        [
            ({"photo_url": "https://z.example/p/a.png?x=1"}, "a.png", "image/png"),
            ({"photo_url": "https://z.example/p/123"}, "photo.jpg", "image/jpeg"),
            ({"photo_url": "https://z.example/p/a.bin"}, "a.bin", "image/jpeg"),
            ({"voice_url": "https://z.example/v/1"}, "voice.aac", "audio/"),
            ({"voice_url": "https://z.example/v/a.unknownext"}, "a.unknownext", "audio/aac"),
            (
                {"file_url": "https://z.example/f/1", "file_name": "../a\\b.pdf", "file_size": 5},
                "b.pdf",
                "application/pdf",
            ),
            ({"file_url": "https://z.example/f/c.pdf"}, "c.pdf", "application/pdf"),
        ],
    )
    def test_a_file_is_named_and_typed(
        self, adapter: ZaloAdapter, fields: dict[str, Any], name: str, kind: str
    ) -> None:
        incoming = adapter.parse_incoming(_event(**fields), "bot")
        assert incoming is not None
        [found] = incoming.attachments
        assert found.filename == name and found.mime_type.startswith(kind)
        assert found.size == fields.get("file_size", 0)

    def test_a_caption_travels_with_its_photo(self, adapter: ZaloAdapter) -> None:
        event = _event(photo_url="https://z.example/a.jpg", caption="Ảnh sản phẩm")
        incoming = adapter.parse_incoming(event, "bot")
        assert incoming is not None and incoming.text == "Ảnh sản phẩm"


class TestAnswering:
    async def test_text_goes_out_as_markdown(self, adapter: ZaloAdapter, zalo: _Zalo) -> None:
        await adapter.send_message(TOKEN, _out("**Chào**"))
        [request] = zalo.requests
        assert str(request.url) == (f"https://bot-api.zaloplatforms.com/bot{TOKEN}/sendMessage")
        assert zalo.bodies == [{"chat_id": CHAT, "text": "**Chào**", "parse_mode": "markdown"}]

    async def test_a_reply_begins_by_typing_and_has_nothing_to_edit(
        self, adapter: ZaloAdapter, zalo: _Zalo
    ) -> None:
        assert await adapter.begin_reply(TOKEN, _out("...")) is None
        assert zalo.methods == ["sendChatAction"]

    async def test_a_chart_and_a_file_follow_the_text(
        self, adapter: ZaloAdapter, zalo: _Zalo
    ) -> None:
        report = OutgoingAttachment("report.pdf", b"%PDF", "application/pdf")
        await adapter.send_message(TOKEN, _out("Đây", image_png=b"png", attachments=[report]))
        assert zalo.methods == ["sendMessage", "sendPhoto", "sendFile"]
        assert b'name="photo"' in zalo.requests[1].content
        assert b'filename="report.pdf"' in zalo.requests[2].content
        assert CHAT.encode() in zalo.requests[2].content

    async def test_a_photo_too_big_for_a_photo_is_sent_as_a_file(
        self, adapter: ZaloAdapter, zalo: _Zalo
    ) -> None:
        big = OutgoingAttachment("a.png", b"0" * (MAX_PHOTO_BYTES + 1), "image/png")
        await adapter.send_message(TOKEN, _out(attachments=[big]))
        assert zalo.methods == ["sendFile"]

    @pytest.mark.parametrize(("name", "content"), [("run.exe", b"MZ"), ("empty.pdf", b"")])
    async def test_a_refused_file_sends_nothing_at_all(
        self, adapter: ZaloAdapter, zalo: _Zalo, name: str, content: bytes
    ) -> None:
        item = OutgoingAttachment(name, content, "application/octet-stream")
        with pytest.raises(ExternalServiceError, match="50 MB"):
            await adapter.send_message(TOKEN, _out("half", attachments=[item]))
        assert zalo.requests == []

    @pytest.mark.parametrize(
        ("code", "said"), [(401, "bot token"), (429, "quota"), (500, "unavailable")]
    )
    async def test_a_refusal_inside_a_200_is_an_error(
        self, adapter: ZaloAdapter, zalo: _Zalo, code: int, said: str
    ) -> None:
        zalo.refuse(code)
        with pytest.raises(ZaloApiError, match=said) as refused:
            await adapter.send_message(TOKEN, _out("x"))
        assert refused.value.zalo_code == code
        assert len(zalo.requests) == 1

    async def test_an_answer_that_is_not_json_is_an_error(
        self, adapter: ZaloAdapter, zalo: _Zalo
    ) -> None:
        zalo.answer = lambda _request: httpx.Response(502, text="<html>")
        with pytest.raises(ZaloApiError) as refused:
            await adapter.send_message(TOKEN, _out("x"))
        assert refused.value.zalo_code is None


@pytest.mark.security
class TestTheTokenStaysUnseen:
    async def test_neither_logs_nor_the_error_carry_it(
        self, adapter: ZaloAdapter, zalo: _Zalo, caplog: pytest.LogCaptureFixture
    ) -> None:
        def drop(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

        with caplog.at_level(logging.DEBUG, logger="httpx"):
            await adapter.send_message(TOKEN, _out("x"))
            zalo.answer = drop
            with pytest.raises(ZaloApiError) as refused:
                await adapter.send_message(TOKEN, _out("x"))
        assert all(TOKEN in str(request.url) for request in zalo.requests)
        assert any("sendMessage" in record.getMessage() for record in caplog.records)
        assert TOKEN not in caplog.text
        assert TOKEN not in f"{refused.value} {refused.value.details}"
        assert refused.value.__cause__ is None and refused.value.__suppress_context__

    async def test_no_span_of_the_instrumented_transport_carries_it(
        self, monkeypatch: pytest.MonkeyPatch, capfire: CaptureLogfire
    ) -> None:
        """`logfire.instrument_httpx` patches the transport itself, below the token's hiding."""
        monkeypatch.setattr("app.services.channels.zalo.API_URL", "http://127.0.0.1:1")
        logfire.instrument_httpx()
        adapter = ZaloAdapter()
        try:
            with logfire.span("turn"), pytest.raises(ZaloApiError):
                await adapter.send_message(TOKEN, _out("x"))
        finally:
            HTTPXClientInstrumentor().uninstrument()
            await adapter.aclose()
        spans = capfire.exporter.exported_spans_as_dict(include_instrumentation_scope=True)
        assert any(span["name"] == "turn" for span in spans)
        assert TOKEN not in json.dumps(spans, default=str)


class TestPrompts:
    async def test_choices_are_numbered_from_the_reserved_start(
        self, adapter: ZaloAdapter, zalo: _Zalo, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        reserve, remember = AsyncMock(return_value=3), AsyncMock()
        monkeypatch.setattr(sms_prompts, "reserve", reserve)
        monkeypatch.setattr(sms_prompts, "remember", remember)
        await adapter.send_prompt(
            TOKEN,
            PromptMessage(
                bot_id="bot",
                platform_chat_id=CHAT,
                text="Gửi báo giá?",
                choices=[ChannelChoice("Duyệt", "v1"), ChannelChoice("Từ chối", "v2")],
            ),
        )
        [body] = zalo.bodies
        assert "3 - Duyệt\n4 - Từ chối" in body["text"]
        assert "parse_mode" not in body
        reserve.assert_awaited_once_with("bot", CHAT, 2, platform="zalo")
        remember.assert_awaited_once_with("bot", CHAT, ["v1", "v2"], start=3, platform="zalo")

    async def test_a_settled_prompt_is_forgotten_and_said(
        self, adapter: ZaloAdapter, zalo: _Zalo, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        settle = AsyncMock()
        monkeypatch.setattr(sms_prompts, "settle", settle)
        press = IncomingPress(
            platform="zalo", bot_id="bot", platform_user_id=CHAT, platform_chat_id=CHAT, value="v1"
        )
        await adapter.settle_prompt(TOKEN, press, "Đã duyệt")
        settle.assert_awaited_once_with("bot", CHAT, "v1", platform="zalo")
        assert zalo.bodies == [{"chat_id": CHAT, "text": "Đã duyệt"}]


_PUBLIC = "https://93.184.216.34"


def _file(url: str = f"{_PUBLIC}/a.pdf") -> IncomingAttachment:
    return IncomingAttachment(filename="a.pdf", mime_type="application/pdf", size=0, handle=url)


@pytest.mark.security
class TestDownloading:
    async def _get(
        self, answer: Callable[[httpx2.Request], httpx2.Response], url: str, **limits: Any
    ) -> tuple[bytes, int]:
        calls = 0

        def handle(request: httpx2.Request) -> httpx2.Response:
            nonlocal calls
            calls += 1
            assert TOKEN not in str(request.url)
            return answer(request)

        adapter = ZaloAdapter(file_transport=httpx2.MockTransport(handle))
        try:
            return await adapter.download_attachment(TOKEN, _file(url), **limits), calls
        finally:
            await adapter.aclose()

    async def test_a_file_is_fetched_through_a_redirect(self) -> None:
        def answer(request: httpx2.Request) -> httpx2.Response:
            if request.url.path == "/a.pdf":
                return httpx2.Response(302, headers={"location": "/b.pdf"})
            return httpx2.Response(200, content=b"%PDF")

        assert await self._get(answer, f"{_PUBLIC}/a.pdf") == (b"%PDF", 2)

    @pytest.mark.parametrize(
        "url", ["http://93.184.216.34/a.pdf", "https://127.0.0.1/a.pdf", "https://10.0.0.1/a"]
    )
    async def test_plain_http_and_private_addresses_are_never_asked(self, url: str) -> None:
        def answer(_request: httpx2.Request) -> httpx2.Response:
            pytest.fail("a refused address was dialled")

        with pytest.raises(ExternalServiceError, match="unavailable"):
            await self._get(answer, url)

    async def test_a_redirect_into_the_private_network_is_refused(self) -> None:
        with pytest.raises(ExternalServiceError, match="unavailable"):
            await self._get(
                lambda _r: httpx2.Response(302, headers={"location": "https://127.0.0.1/x"}),
                f"{_PUBLIC}/a.pdf",
            )

    async def test_endless_redirects_stop(self) -> None:
        with pytest.raises(ExternalServiceError, match="unavailable"):
            await self._get(
                lambda _r: httpx2.Response(302, headers={"location": "/a.pdf"}),
                f"{_PUBLIC}/a.pdf",
            )

    async def test_an_expired_address_is_an_error(self) -> None:
        with pytest.raises(ExternalServiceError, match="unavailable"):
            await self._get(lambda _r: httpx2.Response(404), f"{_PUBLIC}/a.pdf")

    async def test_the_callers_limit_and_the_deployments_both_hold(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def answer(_request: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(200, content=b"12345")

        with pytest.raises(ExternalServiceError, match="upload limit"):
            await self._get(answer, f"{_PUBLIC}/a.pdf", max_bytes=4)
        monkeypatch.setattr(settings, "CHAT_MAX_UPLOAD_SIZE_MB", 0)
        with pytest.raises(ExternalServiceError, match="upload limit"):
            await self._get(answer, f"{_PUBLIC}/a.pdf")


class TestTheWebhook:
    @pytest.mark.security
    async def test_it_is_registered_with_its_secret(
        self, adapter: ZaloAdapter, zalo: _Zalo
    ) -> None:
        zalo.answer = lambda _r: httpx.Response(
            200,
            json={"ok": True, "result": {"verification": {"ok": True, "outcome": "webhook.ok"}}},
        )
        assert await adapter.register_webhook(TOKEN, "https://agenticos.example/z", SECRET)
        assert zalo.bodies == [{"url": "https://agenticos.example/z", "secret_token": SECRET}]

    async def test_an_answer_without_a_verification_is_accepted(self, adapter: ZaloAdapter) -> None:
        assert await adapter.register_webhook(TOKEN, "https://agenticos.example/z", SECRET)

    async def test_an_address_zalo_cannot_reach_is_reported(
        self, adapter: ZaloAdapter, zalo: _Zalo
    ) -> None:
        zalo.answer = lambda _r: httpx.Response(
            200,
            json={"ok": True, "result": {"verification": {"ok": False, "outcome": "http.403"}}},
        )
        with pytest.raises(ExternalServiceError, match=r"http\.403.*firewall or CDN"):
            await adapter.register_webhook(TOKEN, "https://agenticos.example/z", SECRET)

    @pytest.mark.security
    async def test_no_secret_is_no_registration(self, adapter: ZaloAdapter, zalo: _Zalo) -> None:
        with pytest.raises(ChannelNotConfigured):
            await adapter.register_webhook(TOKEN, "https://agenticos.example/z", None)
        assert zalo.requests == []

    async def test_it_is_deleted(self, adapter: ZaloAdapter, zalo: _Zalo) -> None:
        assert await adapter.delete_webhook(TOKEN)
        assert zalo.methods == ["deleteWebhook"]

    async def test_there_is_nothing_to_poll(self, adapter: ZaloAdapter) -> None:
        with pytest.raises(ChannelNotConfigured):
            await adapter.start_polling("bot", TOKEN)
        await adapter.stop_polling("bot")

    async def test_a_private_chat_belongs_to_its_own_person_only(
        self, adapter: ZaloAdapter
    ) -> None:
        assert await adapter.is_channel_member(TOKEN, CHAT, CHAT, api_base_url=None)
        assert not await adapter.is_channel_member(TOKEN, CHAT, "other", api_base_url=None)


def _bot(platform: str = "zalo", secret: str | None = SECRET) -> ChannelBot:
    organization_id = uuid.uuid4()
    bot = ChannelBot(
        id=uuid.uuid4(),
        organization_id=organization_id,
        platform=platform,
        name="bot",
        token_encrypted="",
        secret_key_version=1,
        webhook_mode=True,
    )
    if secret is not None:
        bot.webhook_secret_encrypted = seal(
            secret, scope=VaultScope.organization(organization_id)
        ).ciphertext
    return bot


class TestTheEndpoint:
    async def _post(
        self,
        adapter: ZaloAdapter,
        bot: ChannelBot | None,
        body: bytes,
        header: str | None = SECRET,
    ) -> tuple[int, AsyncMock, AsyncMock]:
        service = MagicMock(find_active=AsyncMock(return_value=bot), queue_message=AsyncMock())
        request = MagicMock(headers={} if header is None else {"x-bot-api-secret-token": header})
        request.body = AsyncMock(return_value=body)
        with patch.object(route, "get_adapter", return_value=adapter):
            try:
                answered = await route.zalo_webhook(uuid.uuid4(), request, service)
            except HTTPException as refused:
                return refused.status_code, service.queue_message, request.body
        return answered.status_code, service.queue_message, request.body

    async def test_a_message_is_queued(self, adapter: ZaloAdapter) -> None:
        status, queue, _ = await self._post(
            adapter, _bot(), json.dumps(_event(text="chào")).encode()
        )
        assert status == 200
        assert queue.await_args.args[1].text == "chào"

    @pytest.mark.parametrize("body", [b"", b"not json", b"[]", b'{"event_name":"test"}'])
    async def test_a_reachability_test_is_answered_and_queues_nothing(
        self, adapter: ZaloAdapter, body: bytes
    ) -> None:
        status, queue, _ = await self._post(adapter, _bot(), body)
        assert status == 200
        queue.assert_not_awaited()

    async def test_an_unknown_bot_is_answered_without_reading(self, adapter: ZaloAdapter) -> None:
        status, queue, read = await self._post(adapter, None, b"{}")
        assert status == 200
        queue.assert_not_awaited()
        read.assert_not_awaited()

    @pytest.mark.security
    @pytest.mark.parametrize(
        ("bot", "header"),
        [
            (_bot(), "wrong"),
            (_bot(), "sai-bí-mật"),
            (_bot(), None),
            (_bot(secret=None), SECRET),
            (_bot(platform="telegram"), SECRET),
        ],
    )
    async def test_a_bad_secret_is_refused_before_the_body_is_read(
        self, adapter: ZaloAdapter, bot: ChannelBot, header: str | None
    ) -> None:
        status, queue, read = await self._post(adapter, bot, b"{}", header)
        assert status == 403
        queue.assert_not_awaited()
        read.assert_not_awaited()


class TestRegisteringABot:
    def test_a_zalo_bot_is_a_webhook_bot(self) -> None:
        assert ChannelBotCreate(platform="zalo", name="Helper", token=TOKEN).webhook_mode is True

    @pytest.mark.security
    @pytest.mark.parametrize(
        "fields", [{"webhook_url": "https://other.example"}, {"webhook_secret": "s" * 16}]
    )
    def test_its_address_and_secret_are_ours(self, fields: dict[str, str]) -> None:
        with pytest.raises(ValidationError, match="set by AgenticOS"):
            ChannelBotCreate(platform="zalo", name="Helper", token=TOKEN, **fields)

    @pytest.mark.security
    @pytest.mark.parametrize("token", ["not-a-token", "123:abc/../x", "123:a b", "123:a?b"])
    def test_a_token_that_would_change_the_path_is_refused(self, token: str) -> None:
        with pytest.raises(BadRequestError) as refused:
            ChannelBotService._checked_token("zalo", token)
        assert refused.value.details["fields"][0]["field"] == "token"
        assert ChannelBotService._checked_token("zalo", TOKEN) == TOKEN

    @pytest.mark.parametrize(
        "fields",
        [
            {"webhook_mode": False},
            {"webhook_url": "https://other.example"},
            {"webhook_secret": "s" * 16},
        ],
    )
    async def test_an_update_cannot_replace_the_webhook(self, fields: dict[str, object]) -> None:
        bot = _bot()
        service = ChannelBotService(AsyncMock(), organization_id=bot.organization_id)
        with (
            patch.object(service, "get", new=AsyncMock(return_value=bot)),
            pytest.raises(BadRequestError) as refused,
        ):
            await service.update(bot.id, ChannelBotUpdate.model_validate(fields), MagicMock())
        assert refused.value.details["fields"][0]["field"] == "webhook_mode"

    @pytest.mark.security
    async def test_a_new_token_revokes_the_old_bots_secret(self) -> None:
        bot = _bot()
        service = ChannelBotService(MagicMock(), organization_id=bot.organization_id)
        with (
            patch.object(service, "get", new=AsyncMock(return_value=bot)),
            patch(
                "app.services.channel_bot.channel_bot_repo.update", new=AsyncMock(return_value=bot)
            ) as update,
        ):
            await service.update(bot.id, ChannelBotUpdate(token="999999:new-token"), MagicMock())
        stored = update.await_args.kwargs["update_data"]["webhook_secret_encrypted"]
        assert unseal(stored, scope=VaultScope.organization(bot.organization_id)) != SECRET


class TestFormatting:
    @pytest.mark.parametrize(
        ("markdown", "expected"),
        [
            ("**đậm** và *nghiêng*", "**đậm** và *nghiêng*"),
            ("```python\na = 1\n\nb = `x`\n```", "`a = 1`\n\nb = `x`"),
            ("~~~\n**raw**\n~~~", "`**raw**`"),
            ("[Tài liệu](https://a.vn/x)", "Tài liệu (https://a.vn/x)"),
            ("[https://a.vn](https://a.vn)", "https://a.vn"),
            ("![ảnh](https://a.vn/i.png)", "ảnh (https://a.vn/i.png)"),
            ("Xem https://a.vn/my_file_x.", "Xem `https://a.vn/my_file_x`."),
            ("`https://a.vn/a_b`", "`https://a.vn/a_b`"),
            ("| A | B |\n|---|---|\n| 1 | 2 |", "A | B\n1 | 2"),
            ("a\x000\x00b", "a0b"),
        ],
    )
    def test_markdown_zalo_cannot_draw_is_rewritten(self, markdown: str, expected: str) -> None:
        assert to_zalo(markdown) == expected

    def test_a_long_answer_is_split_within_the_limit(self) -> None:
        pieces = to_messages("từ " * 1500)
        assert len(pieces) > 1
        assert all(len(p.encode("utf-16-le")) // 2 <= MAX_TEXT_UNITS for p in pieces)

    def test_a_blank_answer_sends_nothing(self) -> None:
        assert to_messages(" \n ") == []
