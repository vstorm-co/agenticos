"""Outbound Feishu/Lark event subscription, supervised by the channel stream owner."""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import partial
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus

from app.services.channels import connection_state
from app.services.channels.exceptions import ChannelNotConfigured
from app.services.channels.feishu_auth import (
    FeishuAuthError,
    FeishuCredentials,
    FeishuSubscriptionError,
)
from app.services.channels.feishu_frames import MAX_PAYLOAD, Fragments, Frame, parse, ping, reply
from app.services.channels.feishu_protocol import FeishuProtocolError

logger = logging.getLogger(__name__)
Receiver = Callable[[UUID, FeishuCredentials, bytes], Awaitable[None]]
_REFUSED = "Feishu / Lark rejected the connection. Check the edition, app credentials and connection limit."
_DROPPED = "Feishu / Lark connection lost. Check outbound HTTPS and WebSocket access."
# A websocket library's DEBUG trace includes the signed URL and entire frames.
_WIRE_LOG = logging.getLogger("feishu.transport")
_WIRE_LOG.disabled = True


class _Direct(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        """A redirect must never carry a signed connection outside its edition."""
        return exc


@dataclass(frozen=True)
class Endpoint:
    url: str = field(repr=False)
    service: int
    interval: int


def _interval(config: object) -> int:
    interval = config.get("PingInterval") if isinstance(config, dict) else None
    return interval if type(interval) is int and 1 <= interval <= 300 else 120


async def discover(client: httpx.AsyncClient, credentials: FeishuCredentials) -> Endpoint:
    """Get a fresh, edition-specific URL on every connection, never from user input."""
    response = await client.post(
        credentials.host + "/callback/ws/endpoint",
        json={"AppID": credentials.app_id, "AppSecret": credentials.app_secret.get_secret_value()},
        headers={"locale": "zh"},
        timeout=10,
        follow_redirects=False,
    )
    if response.status_code in (401, 403):
        raise ChannelNotConfigured(message=_REFUSED)
    response.raise_for_status()
    body = response.json()
    code = body["code"]
    if code in (1, 1000040343):
        raise RuntimeError("Feishu endpoint unavailable")
    if code != 0:
        raise ChannelNotConfigured(message=_REFUSED)
    data = body["data"]
    url = data["URL"]
    parsed = urlsplit(url)
    suffix = ".feishu.cn" if credentials.region == "cn" else ".larksuite.com"
    if (
        parsed.scheme != "wss"
        or not (parsed.hostname or "").endswith(suffix)
        or parsed.port not in (None, 443)
        or parsed.username is not None
        or parsed.fragment
    ):
        raise ValueError("invalid Feishu socket endpoint")
    service = int(parse_qs(parsed.query)["service_id"][0])
    if not 0 <= service <= 2**31 - 1:
        raise ValueError("invalid Feishu service id")
    return Endpoint(url, service, _interval(data.get("ClientConfig")))


async def _deliver(
    socket: ClientConnection, frame: Frame, deliver: Callable[[], Awaitable[None]], bot_id: UUID
) -> None:
    # Return success only after the receiver's database context has committed.
    started = time.monotonic()
    try:
        async with asyncio.timeout(2.6):
            await deliver()
        code = 200
    except (FeishuAuthError, FeishuProtocolError, UnicodeDecodeError) as exc:
        # Only locally defined reason codes are safe; a decoding error can quote the payload.
        reason = exc.reason if isinstance(exc, FeishuSubscriptionError) else type(exc).__name__
        logger.warning("feishu_socket_event_refused bot_id=%s reason=%s", bot_id, reason)
        code = 400
    except Exception as exc:
        # The provider and database exceptions may include credentials or message bodies.
        logger.warning("Feishu admission failed for %s (%s)", bot_id, type(exc).__name__)
        code = 500
    await socket.send(reply(frame, code, int((time.monotonic() - started) * 1000)))


async def listen(
    socket: ClientConnection,
    endpoint: Endpoint,
    bot_id: UUID,
    credentials: FeishuCredentials,
    receive: Receiver,
) -> None:
    """Keep pbbp2 heartbeats moving even during a burst of database admissions."""
    fragments = Fragments()
    loop = asyncio.get_running_loop()
    interval = endpoint.interval
    next_ping = loop.time()
    awaiting_pong = False
    async with asyncio.TaskGroup() as group:
        pending: set[asyncio.Task[None]] = set()
        while True:
            if loop.time() >= next_ping:
                if awaiting_pong:
                    raise TimeoutError("missing Feishu heartbeat")
                await socket.send(ping(endpoint.service))
                awaiting_pong = True
                next_ping = loop.time() + interval
            try:
                async with asyncio.timeout_at(next_ping):
                    raw = await socket.recv()
            except TimeoutError:
                continue
            frame = parse(raw)
            headers = {header.key: header.value for header in frame.headers}
            if frame.method == 0:
                if headers.get("type") == "pong":
                    awaiting_pong = False
                    if frame.payload:
                        interval = _interval(json.loads(frame.payload))
                        next_ping = loop.time() + interval
                    await connection_state.record_up(bot_id)
                continue
            # Both schema-2 message events and card.action.trigger use "event".
            if headers.get("type") != "event":
                continue
            payload = fragments.assemble(headers, frame.payload)
            if payload is None:
                continue
            if len(pending) >= 16:
                await socket.send(reply(frame, 500, 0))
                continue
            task = group.create_task(
                _deliver(socket, frame, partial(receive, bot_id, credentials, payload), bot_id)
            )
            pending.add(task)
            task.add_done_callback(pending.discard)


async def session(
    client: httpx.AsyncClient, bot_id: UUID, credentials: FeishuCredentials, receive: Receiver
) -> None:
    """One attempt. The shared supervisor owns retries and persistent failure status."""
    try:
        endpoint = await discover(client, credentials)
        async with _Direct(
            endpoint.url,
            logger=_WIRE_LOG,
            proxy=None,
            compression=None,
            max_size=MAX_PAYLOAD + 65536,
            open_timeout=10,
            close_timeout=3,
        ) as socket:
            await connection_state.record_up(bot_id)
            await listen(socket, endpoint, bot_id, credentials, receive)
    except ChannelNotConfigured:
        raise
    except InvalidStatus as exc:
        headers = exc.response.headers
        if (
            headers.get("handshake-status") == "403"
            or headers.get("handshake-autherrcode") == "1000040350"
        ):
            raise ChannelNotConfigured(message=_REFUSED) from None
        raise RuntimeError(_DROPPED) from None
    except Exception as exc:
        # supervise_stream logs tracebacks. Never pass it a URL, close reason or raw data.
        raise RuntimeError(f"{_DROPPED} ({type(exc).__name__})") from None
