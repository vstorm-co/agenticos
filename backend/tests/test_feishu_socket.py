"""Exercise the two editions against a local websocket peer, never a live app."""

import asyncio
import json
import logging
import uuid
from dataclasses import replace
from functools import partial
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.exceptions import InvalidStatus
from websockets.http11 import Response

from app.db.session import _managed_session
from app.services.channels import feishu_socket as ws
from app.services.channels.exceptions import ChannelNotConfigured
from app.services.channels.feishu import FeishuAdapter
from app.services.channels.feishu_auth import FeishuAuthError, FeishuCredentials
from app.services.channels.feishu_frames import (
    _FRAME,
    MAX_PAYLOAD,
    Fragments,
    FrameError,
    parse,
    ping,
)
from app.services.channels.feishu_inbound import receive_socket
from app.services.channels.feishu_protocol import FeishuProtocolError
from tests.test_feishu import BOT_ID, CN, INBOUND, INTL, SECRET, _bot, message_event

pytestmark = pytest.mark.anyio
BOT = uuid.UUID(BOT_ID)
URL = "wss://msg-frontier.feishu.cn/ws?service_id=23&ticket=private"


def _frame(kind: str, payload: bytes = b"", *, index: int = 0, count: int = 1) -> bytes:
    frame = _FRAME(seq_id=42, log_id=91, service=23, method=int(kind not in ("ping", "pong")))
    for key, value in {
        "message_id": "m",
        "type": kind,
        "sum": str(count),
        "seq": str(index),
    }.items():
        frame.headers.add(key=key, value=value)
    frame.payload = payload
    return frame.SerializeToString()


def test_reference_wire_and_bounds() -> None:
    assert ping(23) == bytes.fromhex("08001000181720002a0c0a0474797065120470696e67")
    for raw in ("text", b"\xff", b"", b"\x08\x00\x10\x00\x18\x01\x20\x02"):
        with pytest.raises(FrameError):
            parse(raw)
    parts = Fragments()
    headers = {"message_id": "m", "seq": "1", "sum": "2"}
    assert parts.assemble(headers, b"B") is None
    assert parts.assemble(headers, b"B") is None
    for changed in ({}, {"seq": "-1"}, {"sum": "200"}, {"sum": "3"}):
        with pytest.raises(FrameError):
            parts.assemble(headers | changed, b"different")
    assert parts.assemble(headers | {"seq": "0"}, b"A") == b"AB"
    assert parts.assemble(headers, b"B") is None
    with pytest.raises(FrameError):
        parts.assemble(headers | {"seq": "0"}, b"x" * MAX_PAYLOAD)
    for i in range(15):
        assert parts.assemble(headers | {"message_id": str(i)}, b"B") is None
    with pytest.raises(FrameError):
        parts.assemble(headers | {"message_id": "over"}, b"C")


@pytest.mark.security
@pytest.mark.parametrize(
    "url",
    [
        URL.replace("wss:", "ws:"),
        URL.replace("feishu.cn", "larksuite.com"),
        URL.replace("feishu.cn", "feishu.cn.example.com"),
        URL.replace("23", "-1"),
        URL.replace("msg-frontier", "name@msg-frontier"),
        URL.replace("cn/", "cn:8080/"),
        URL + "#fragment",
    ],
)
async def test_refuse_untrusted_discovery(url: str) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"code": 0, "data": {"URL": url}})
        )
    ) as client:
        with pytest.raises(ValueError):
            await ws.discover(client, CN)


@pytest.mark.security
@pytest.mark.parametrize(
    ("status", "code", "error"),
    [
        (403, 0, ChannelNotConfigured),
        (200, 1000040350, ChannelNotConfigured),
        (200, 1, RuntimeError),
        (502, 1, RuntimeError),
    ],
)
async def test_discovery_errors_do_not_echo_secrets(
    status: int, code: int, error: type[Exception]
) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(status, json={"code": code, "msg": SECRET})
        )
    ) as client:
        with pytest.raises(error) as caught:
            await ws.session(client, BOT, CN, AsyncMock())
    assert SECRET not in str(caught.value)


@pytest.mark.security
@pytest.mark.parametrize("status", ["403", "503"])
async def test_handshake_errors_never_follow_a_redirect_or_log_a_ticket(status: str) -> None:
    exc = InvalidStatus(Response(302, "private", Headers({"handshake-status": status})))
    assert ws._Direct(URL).process_redirect(exc) is exc
    with (
        patch.object(ws, "discover", return_value=ws.Endpoint(URL, 23, 60)),
        patch.object(ws, "_Direct", side_effect=exc),
        pytest.raises(ChannelNotConfigured if status == "403" else RuntimeError) as caught,
    ):
        await ws.session(AsyncMock(), BOT, CN, AsyncMock())
    assert "private" not in str(caught.value)


@pytest.mark.parametrize("credentials", [CN, INTL])
async def test_socket_reconnects_and_only_acknowledges_after_commit(
    credentials: FeishuCredentials, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts = 0
    done = asyncio.Event()
    commits: list[bytes] = []
    replies: list[int] = []
    urls: list[str] = []
    host = "feishu.cn" if credentials == CN else "larksuite.com"
    url = URL.replace("feishu.cn", host)

    def bootstrap(request: httpx.Request) -> httpx.Response:
        assert request.url == f"https://open.{host}/callback/ws/endpoint"
        assert json.loads(request.content) == {"AppID": credentials.app_id, "AppSecret": SECRET}
        return httpx.Response(200, json={"code": 0, "data": {"URL": url}})

    async def receive(bot_id: uuid.UUID, identity: FeishuCredentials, payload: bytes) -> None:
        assert (bot_id, identity) == (BOT, credentials)
        if payload == b"wrong":
            raise FeishuAuthError("foreign tenant")
        if payload == b"rollback":
            raise RuntimeError(SECRET)
        await asyncio.sleep(0)
        commits.append(payload)

    async def peer(socket: ServerConnection) -> None:
        nonlocal attempts
        attempts += 1
        assert await socket.recv() == ping(23)
        if attempts == 1:
            return
        await socket.send(_frame("ping"))
        await socket.send(_frame("pong"))
        await socket.send(_frame("pong", b'{"PingInterval":60}'))
        await socket.send(_frame("card"))
        payload = b"hello"
        await socket.send(_frame("event", payload[3:], index=1, count=2))
        await socket.send(_frame("event", payload[:3], count=2))
        for data in (None, b"wrong", b"rollback"):
            if data is not None:
                await socket.send(_frame("event", data))
            ack = parse(await socket.recv())
            assert commits == [payload]
            assert ack.service == 23 and any(h.key == "biz_rt" for h in ack.headers)
            replies.append(json.loads(ack.payload)["code"])
        done.set()
        await socket.wait_closed()

    async with serve(peer, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]

        def local(uri: str, **kwargs: object) -> connect:
            urls.append(uri)
            return connect(f"ws://127.0.0.1:{port}", proxy=None)

        monkeypatch.setattr(ws, "_Direct", local)
        monkeypatch.setattr("app.services.channels.base.RECONNECT_FLOOR_SECONDS", 0.01)
        adapter = FeishuAdapter(receive=receive)
        await adapter._client.aclose()
        adapter._client = httpx.AsyncClient(transport=httpx.MockTransport(bootstrap))
        try:
            await adapter.start_polling(BOT_ID, credentials.encode())
            await adapter.start_polling(BOT_ID, credentials.encode())
            await asyncio.wait_for(done.wait(), 5)
        finally:
            await adapter.aclose()
        assert not adapter._socket_tasks
    assert urls == [url, url]
    assert replies == [200, 400, 500]


@pytest.mark.security
@pytest.mark.parametrize(
    "reason",
    [
        "inactive_subscription",
        "edition_mismatch",
        "app_mismatch",
        "stale_generation",
        "tenant_mismatch",
        "FeishuProtocolError",
        "UnicodeDecodeError",
    ],
)
async def test_refusal_diagnoses_the_socket_without_logging_event_data(
    reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    bot = _bot(webhook_mode=False, authorization_generation=uuid.uuid4())
    credentials = replace(
        CN, cache_scope=f"{bot.organization_id}:{BOT}:{bot.authorization_generation}"
    )
    event = message_event(chat_type="p2p", content={"text": "private message"})
    if reason == "edition_mismatch":
        bot.feishu_region = "intl"
    elif reason == "app_mismatch":
        event["header"]["app_id"] = "cli_wrong"
    elif reason == "tenant_mismatch":
        event["header"]["tenant_key"] = "wrong_tenant"
    elif reason == "stale_generation":
        bot.authorization_generation = uuid.uuid4()
    event["header"]["token"] = SECRET
    raw = json.dumps(event).encode()
    if reason == "FeishuProtocolError":
        raw = raw[:-1]
    elif reason == "UnicodeDecodeError":
        raw += b"\xff"
    socket = AsyncMock()
    # Exercise the real transaction boundary: a rejected subscription rolls back
    # but must not produce a second, misleading database error and traceback.
    db = MagicMock(commit=AsyncMock(), rollback=AsyncMock(), info={})
    sessions = MagicMock()
    sessions.return_value.__aenter__.return_value = db
    with (
        patch(f"{INBOUND}.get_db_context", return_value=_managed_session(sessions)),
        patch(f"{INBOUND}.ChannelBotService") as service,
        patch(f"{INBOUND}.admit") as admit,
    ):
        service.return_value.find_active = AsyncMock(
            return_value=None if reason == "inactive_subscription" else bot
        )
        await ws._deliver(
            socket, parse(_frame("event", raw)), partial(receive_socket, BOT, credentials, raw), BOT
        )
    admit.assert_not_awaited()
    db.commit.assert_not_awaited()
    if reason in ("FeishuProtocolError", "UnicodeDecodeError"):
        sessions.assert_not_called()
    else:
        db.rollback.assert_awaited_once()
    assert not [record for record in caplog.records if record.levelno >= logging.ERROR]
    socket.send.assert_awaited_once()
    assert json.loads(parse(socket.send.await_args.args[0]).payload) == {"code": 400}
    records = [record for record in caplog.records if record.name == ws.__name__]
    assert len(records) == 1
    assert records[0].getMessage() == f"feishu_socket_event_refused bot_id={BOT} reason={reason}"
    assert records[0].exc_info is None
    for private in (
        SECRET,
        "private message",
        "wrong_tenant",
        "cli_wrong",
        credentials.cache_scope,
    ):
        assert private not in str(vars(records[0]))


async def test_missing_pong_ends_the_session() -> None:
    peer = AsyncMock()
    peer.recv.side_effect = asyncio.Event().wait
    with pytest.raises(ExceptionGroup) as caught:
        await ws.listen(peer, ws.Endpoint(URL, 23, 1), BOT, CN, AsyncMock())
    assert isinstance(caught.value.exceptions[0], TimeoutError)


async def test_overload_does_not_queue_unbounded_tasks() -> None:
    socket = AsyncMock()
    socket.recv.side_effect = [_frame("event", b"x")] * 17 + [ValueError()]
    blocked = asyncio.Event()

    async def slow_admission(
        _bot_id: uuid.UUID, _credentials: FeishuCredentials, _payload: bytes
    ) -> None:
        await blocked.wait()

    with pytest.raises(ExceptionGroup):
        await ws.listen(socket, ws.Endpoint(URL, 23, 60), BOT, CN, slow_admission)
    assert json.loads(parse(socket.send.await_args.args[0]).payload)["code"] == 500


@pytest.mark.security
async def test_socket_rechecks_bot_generation_edition_and_tenant() -> None:
    event = message_event(chat_type="p2p")
    del event["header"]["token"]
    bot = _bot(webhook_mode=False, authorization_generation=uuid.uuid4())
    credentials = replace(
        CN, cache_scope=f"{bot.organization_id}:{bot.id}:{bot.authorization_generation}"
    )
    service = MagicMock(find_active=AsyncMock(), queue_message=AsyncMock())
    with (
        patch(f"{INBOUND}.get_db_context", return_value=MagicMock()),
        patch(f"{INBOUND}.ChannelBotService", return_value=service),
    ):
        raw = json.dumps(event).encode()
        service.find_active.return_value = bot
        await receive_socket(BOT, credentials, raw)
        for invalid in (
            None,
            _bot(),
            _bot(webhook_mode=False, feishu_region="intl"),
            _bot(webhook_mode=False),
        ):
            service.find_active.return_value = invalid
            with pytest.raises(FeishuAuthError):
                await receive_socket(BOT, credentials, raw)
        service.find_active.return_value = bot
        for wrong in (message_event(app_id="cli_other"), message_event(tenant="other")):
            with pytest.raises(FeishuAuthError):
                await receive_socket(BOT, credentials, json.dumps(wrong).encode())
        with pytest.raises(FeishuProtocolError):
            await receive_socket(
                BOT, credentials, b'{"type":"url_verification","challenge":"x","token":"y"}'
            )
        service.queue_message.assert_awaited_once()
