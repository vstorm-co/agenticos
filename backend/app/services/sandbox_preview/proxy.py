"""The preview hosts, served by the API process before anything else sees them (#3184).

A request whose `Host` names a preview never reaches the console's middleware or
router: it carries no console cookie, needs no CORS, and must not get the
console's security headers, which would forbid the very framing it exists for.
So this is the outermost middleware and dispatches on the host alone.

Every relayed request is rechecked through `SandboxPreviewService.authorize`.
A dev server's first load is hundreds of module requests, so a positive answer
is reused for a few seconds per cookie; a WebSocket is rechecked on an interval
and closed when the answer changes.

A path with a `.` or `..` segment is refused before anything is relayed: the
upstream address is the sandboxd preview route with the browser's path appended,
and an HTTP client resolves dot segments, which would climb out of that route
into the rest of sandboxd's API. The maintenance switch closes preview hosts
too.

A request or WebSocket whose `Origin` is another site is refused: previews
framed in one console share its cookie partition, so one preview's page could
otherwise reach another preview with that preview's cookie. A streamed response
is rechecked like a WebSocket, and ends when the browser leaves.

Before forwarding, the proxy drops `Cookie`, `Authorization`, the API key
header, hop-by-hop and `X-Sandbox-*` headers. sandboxd's own redirects are
never followed: they would carry the sandbox token to wherever they point. On
the way back it drops cookies scoped beyond the preview's own host or named
like its own, and refuses redirects to other sites.
"""

import html
import logging
from collections.abc import AsyncIterator
from contextlib import suppress
from datetime import UTC, datetime
from time import monotonic
from typing import Literal
from urllib.parse import parse_qs, quote, unquote, urlsplit, urlunsplit
from uuid import UUID

import anyio
import httpx
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from app.core.config import settings
from app.core.exceptions import AppException
from app.core.maintenance import in_maintenance
from app.core.security import (
    SandboxPreviewClaim,
    create_sandbox_preview_token,
    read_sandbox_preview_token,
)
from app.db.session import get_db_context
from app.services.sandbox_preview.origin import (
    ENTRY_PATH,
    PATH_SAFE,
    preview_id_from_host,
    preview_origin,
)
from app.services.sandbox_preview.remote import PREVIEW_ERROR_HEADER, PreviewUpstream, relay_client
from app.services.sandbox_preview.service import AuthorizedPreview, SandboxPreviewService

logger = logging.getLogger(__name__)

COOKIE = "__Host-agenticos-preview"
CACHE_SECONDS = 5.0
RECHECK_SECONDS = 30.0
MAX_BODY_BYTES = 32 * 1024 * 1024
_CACHE_LIMIT = 4096
_WS_MAX_MESSAGE = 16 * 1024 * 1024

_HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",  # codespell:ignore te
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)
_DROP_REQUEST = _HOP_BY_HOP | {
    "authorization",
    "cookie",
    "forwarded",
    "host",
    "x-forwarded-for",
    "x-forwarded-host",
    "x-forwarded-proto",
    "x-real-ip",
}
# Where a dev server says it is when it redirects; never bound to here.
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1"})  # noqa: S104
# Close codes a server may not send itself; anything abnormal becomes 1011.
_RESERVED_CLOSE = frozenset({1005, 1006, 1015})


class _BodyTooLarge(Exception):
    pass


class _connect_without_redirects(connect):
    """`connect`, refusing a redirect: a followed one keeps `X-Sandbox-Token`."""

    def process_redirect(self, exc: Exception) -> Exception:
        return exc


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope["headers"]:
        if key.lower() == name:
            return value.decode("latin-1")
    return None


def _cookie(scope: Scope) -> str | None:
    """This proxy's cookie from the request's `Cookie` header.

    Split by hand: `SimpleCookie` parses `Set-Cookie`, and given a request header
    it reads an app cookie named `expires` or `path` as an attribute, or stops at
    an unbalanced quote, and loses every cookie after it.
    """
    for part in (_header(scope, b"cookie") or "").split(";"):
        name, separator, value = part.strip().partition("=")
        if separator and name == COOKIE:
            return value
    return None


def _climbs(scope: Scope) -> bool:
    """Whether the path has a dot segment, as sent or once percent-decoded."""
    raw = (scope.get("raw_path") or scope["path"].encode()).decode("latin-1")
    decoded = unquote(raw).replace("\\", "/")
    return any(segment in (".", "..") for segment in (*raw.split("/"), *decoded.split("/")))


async def _closed_for_maintenance() -> bool:
    try:
        closed = await in_maintenance()
    except Exception:
        # As `MaintenanceModeMiddleware`: a switch that cannot be read does not
        # close anything.
        logger.exception("maintenance_check_failed")
        return False
    return closed


def _console_origin() -> str:
    url = urlsplit(settings.FRONTEND_URL)
    return f"{url.scheme}://{url.netloc}"


def _frame_ancestors() -> tuple[bytes, bytes]:
    return (b"content-security-policy", f"frame-ancestors {_console_origin()}".encode())


# Previews share a site, and the cookie goes with any request to its host, so a
# page in one preview could load another's scripts with `<script src>`: no
# Origin is sent, and the response runs in the loading page. This header has the
# browser refuse to hand any response to another origin, the server's own check
# of `Sec-Fetch-*` below refusing the request before it reaches the app.
_SAME_ORIGIN_ONLY = (b"cross-origin-resource-policy", b"same-origin")


def _foreign_subresource(scope: Scope) -> bool:
    """A request another origin's page made for a resource, rather than a navigation."""
    site = _header(scope, b"sec-fetch-site")
    if site is None or site.lower() in ("same-origin", "none"):
        return False
    return (_header(scope, b"sec-fetch-mode") or "").lower() != "navigate"


async def _page(send: Send, status: int, message: str) -> None:
    """A small page in the frame instead of a blank one or a JSON error."""
    body = (
        "<!doctype html><meta charset=utf-8><title>Preview</title>"
        '<body style="font:14px system-ui,sans-serif;margin:2rem;color:#444">'
        f"<p>{html.escape(message)}</p></body>"
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"text/html; charset=utf-8"),
                (b"content-length", str(len(body)).encode()),
                (b"cache-control", b"no-store"),
                (
                    b"content-security-policy",
                    f"default-src 'none'; style-src 'unsafe-inline'; "
                    f"frame-ancestors {_console_origin()}".encode(),
                ),
                (b"x-content-type-options", b"nosniff"),
                _SAME_ORIGIN_ONLY,
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _location(value: str, own_origin: str) -> str | None:
    """A redirect kept on the preview's host, or `None` for one that leaves it."""
    # Browsers read a backslash in a URL as a slash, so `/\evil.example` leaves.
    value = value.replace("\\", "/")
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        if (parts.hostname or "") not in _LOOPBACK and (
            f"{parts.scheme}://{parts.netloc}" != own_origin
        ):
            return None
        path = parts.path or "/"
    else:
        path = parts.path
    # A path starting `//` would be read as another host by the browser.
    if path.startswith("//"):
        path = "/" + path.lstrip("/")
    return urlunsplit(("", "", path, parts.query, parts.fragment))


def _response_headers(response: httpx.Response, own_origin: str) -> list[tuple[bytes, bytes]] | str:
    headers: list[tuple[bytes, bytes]] = [_frame_ancestors(), _SAME_ORIGIN_ONLY]
    # The raw bytes: a decoded value may hold characters Latin-1 cannot encode
    # again, and latin-1 round-trips any byte the app sent.
    for raw_name, raw_value in response.headers.raw:
        name = raw_name.decode("latin-1").lower()
        value = raw_value.decode("latin-1")
        if name in _HOP_BY_HOP or name.startswith("x-sandbox-"):
            continue
        if name == _SAME_ORIGIN_ONLY[0].decode():
            continue
        if name == "set-cookie" and (
            "domain=" in value.lower() or value.lstrip().startswith(f"{COOKIE}=")
        ):
            continue
        if name == "location":
            kept = _location(value, own_origin)
            if kept is None:
                site = urlsplit(value.replace("\\", "/")).netloc
                return f"The app tried to send you to another site ({site})."
            value = kept
        headers.append((name.encode("latin-1"), value.encode("latin-1")))
    return headers


class SandboxPreviewProxy:
    """ASGI middleware: preview hosts are relayed, every other host passes through."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._authorized: dict[str, tuple[float, AuthorizedPreview]] = {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            preview_id = preview_id_from_host(_header(scope, b"host") or "")
            if preview_id is not None:
                if await _closed_for_maintenance():
                    await self._refuse(
                        scope, receive, send, 503, "This deployment is under maintenance."
                    )
                    return
                if _climbs(scope):
                    await self._refuse(
                        scope, receive, send, 400, "This preview address is not allowed."
                    )
                    return
                origin = _header(scope, b"origin")
                if origin is not None and origin.lower() != preview_origin(preview_id):
                    await self._refuse(
                        scope, receive, send, 403, "Another site cannot reach this preview."
                    )
                    return
                if scope["type"] == "http" and _foreign_subresource(scope):
                    await self._refuse(
                        scope, receive, send, 403, "Another site cannot load this preview's files."
                    )
                    return
                if scope["type"] == "http":
                    await self._http(scope, receive, send, preview_id)
                else:
                    await self._websocket(scope, receive, send, preview_id)
                return
        await self.app(scope, receive, send)

    @staticmethod
    async def _refuse(
        scope: Scope, receive: Receive, send: Send, status: int, message: str
    ) -> None:
        if scope["type"] == "http":
            await _page(send, status, message)
            return
        if (await receive())["type"] == "websocket.connect":
            await send({"type": "websocket.close", "code": 1013 if status == 503 else 4400})

    async def _authorize(
        self, token: str, kind: Literal["entry", "session"], preview_id: UUID, *, fresh: bool
    ) -> tuple[SandboxPreviewClaim, AuthorizedPreview] | str:
        """The claim and what it may reach, or the sentence to show instead."""
        claim = read_sandbox_preview_token(token, kind)
        if claim is None or claim.preview_id != preview_id:
            return "This preview link has expired. Open the preview again from its chat."
        cached = None if fresh else self._authorized.get(token)
        if cached is not None and cached[0] > monotonic():
            return claim, cached[1]
        try:
            async with get_db_context() as db:
                authorized = await SandboxPreviewService(db).authorize(claim)
        except AppException as error:
            self._authorized.pop(token, None)
            return error.message
        if len(self._authorized) >= _CACHE_LIMIT:
            self._authorized.clear()
        self._authorized[token] = (monotonic() + CACHE_SECONDS, authorized)
        return claim, authorized

    async def _http(self, scope: Scope, receive: Receive, send: Send, preview_id: UUID) -> None:
        if scope["path"] == ENTRY_PATH:
            await self._enter(scope, send, preview_id)
            return
        token = _cookie(scope)
        if token is None:
            await _page(send, 401, "Open this preview from its chat to see it.")
            return
        result = await self._authorize(token, "session", preview_id, fresh=False)
        if isinstance(result, str):
            await _page(send, 403, result)
            return
        await self._relay(scope, receive, send, result[1].upstream, token, preview_id)

    async def _enter(self, scope: Scope, send: Send, preview_id: UUID) -> None:
        """Exchange a one-minute entry token for this host's own cookie."""
        query = parse_qs(scope["query_string"].decode("latin-1"))
        token = next(iter(query.get("token", [])), None)
        if token is None:
            await _page(
                send, 403, "This preview link is incomplete. Open the preview from its chat."
            )
            return
        result = await self._authorize(token, "entry", preview_id, fresh=True)
        if isinstance(result, str):
            await _page(send, 403, result)
            return
        claim, authorized = result
        session = create_sandbox_preview_token(
            claim, kind="session", expires_at=authorized.expires_at
        )
        max_age = max(0, int((authorized.expires_at - datetime.now(UTC)).total_seconds()))
        cookie = (
            f"{COOKIE}={session}; Path=/; Max-Age={max_age}; Secure; HttpOnly; "
            "SameSite=None; Partitioned"
        )
        await send(
            {
                "type": "http.response.start",
                "status": 303,
                "headers": [
                    # Stored encoded; quoted again so a row from anywhere is ASCII.
                    (b"location", quote(authorized.path, safe=PATH_SAFE).encode("ascii")),
                    (b"set-cookie", cookie.encode("latin-1")),
                    (b"cache-control", b"no-store"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-length", b"0"),
                    _frame_ancestors(),
                ],
            }
        )
        await send({"type": "http.response.body", "body": b""})

    async def _relay(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        upstream: PreviewUpstream,
        token: str,
        preview_id: UUID,
    ) -> None:
        raw_path = (scope.get("raw_path") or scope["path"].encode()).decode("latin-1")
        url = upstream.http_url(raw_path, scope["query_string"].decode("latin-1"))
        if not upstream.within(url):
            # `__call__` refuses dot segments first; this is the last word before
            # the connection's token is attached.
            await _page(send, 400, "That address is not part of this preview.")
            return
        dropped = _DROP_REQUEST | {settings.API_KEY_HEADER.lower()}
        headers = [
            (key, value)
            for key, value in scope["headers"]
            if (name := key.decode("latin-1").lower()) not in dropped
            and not name.startswith("x-sandbox-")
        ]
        headers.append((b"x-sandbox-token", upstream.token.encode("latin-1")))
        has_body = _header(scope, b"content-length") not in (None, "0") or (
            _header(scope, b"transfer-encoding") is not None
        )

        async def body() -> AsyncIterator[bytes]:
            received = 0
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                received += len(chunk)
                if received > MAX_BODY_BYTES:
                    raise _BodyTooLarge
                if chunk:
                    yield chunk
                if not message.get("more_body", False):
                    return

        client = relay_client()
        request = client.build_request(
            scope["method"], url, headers=headers, content=body() if has_body else None
        )
        try:
            response = await client.send(request, stream=True)
        except _BodyTooLarge:
            await _page(send, 413, "That upload is too large for a preview.")
            return
        except httpx.HTTPError:
            await _page(send, 502, "The sandbox did not answer. Ask the agent to check the server.")
            return
        try:
            refusal = response.headers.get(PREVIEW_ERROR_HEADER)
            if refusal is not None:
                await _page(
                    send, 502, f"This preview is {refusal}. Ask the agent to open it again."
                )
                return
            kept = _response_headers(response, preview_origin(preview_id))
            if isinstance(kept, str):
                await _page(send, 502, kept)
                return
            await send(
                {"type": "http.response.start", "status": response.status_code, "headers": kept}
            )
            await self._stream(receive, send, response, token, preview_id)
        finally:
            await response.aclose()

    async def _stream(
        self,
        receive: Receive,
        send: Send,
        response: httpx.Response,
        token: str,
        preview_id: UUID,
    ) -> None:
        """Pass the body on, rechecked like a socket: an event stream can last hours."""
        async with anyio.create_task_group() as group:

            async def browser_leaves() -> None:
                while (await receive())["type"] != "http.disconnect":
                    pass
                group.cancel_scope.cancel()

            group.start_soon(browser_leaves)
            checked = monotonic()
            try:
                async for chunk in response.aiter_raw():
                    if monotonic() - checked >= RECHECK_SECONDS:
                        result = await self._authorize(token, "session", preview_id, fresh=True)
                        if isinstance(result, str):
                            break
                        checked = monotonic()
                    await send({"type": "http.response.body", "body": chunk, "more_body": True})
            except httpx.HTTPError:
                logger.info("sandbox preview response ended early", exc_info=True)
            await send({"type": "http.response.body", "body": b""})
            group.cancel_scope.cancel()

    async def _websocket(
        self, scope: Scope, receive: Receive, send: Send, preview_id: UUID
    ) -> None:
        if (await receive())["type"] != "websocket.connect":
            return
        token = _cookie(scope)
        result = (
            "Open this preview from its chat to see it."
            if token is None
            else await self._authorize(token, "session", preview_id, fresh=False)
        )
        if isinstance(result, str) or token is None:
            await send({"type": "websocket.close", "code": 4403, "reason": "Preview refused"})
            return
        upstream = result[1].upstream
        raw_path = (scope.get("raw_path") or scope["path"].encode()).decode("latin-1")
        url = upstream.ws_url(raw_path, scope["query_string"].decode("latin-1"))
        if not upstream.within(url):
            await send({"type": "websocket.close", "code": 4400})
            return
        try:
            connection = await _connect_without_redirects(
                url,
                subprotocols=scope.get("subprotocols") or None,
                additional_headers=upstream.headers,
                proxy=None,
                open_timeout=10,
                max_size=_WS_MAX_MESSAGE,
            )
        except OSError, TimeoutError, InvalidHandshake, InvalidURI:
            await send({"type": "websocket.close", "code": 1011, "reason": "Sandbox unavailable"})
            return
        async with connection:
            await send({"type": "websocket.accept", "subprotocol": connection.subprotocol})
            await self._pump(receive, send, connection, token, preview_id)

    async def _pump(
        self,
        receive: Receive,
        send: Send,
        connection: ClientConnection,
        token: str,
        preview_id: UUID,
    ) -> None:
        # Whichever side ends first decides the browser's close code; it is sent
        # once the other tasks have stopped, so a refusal is never overtaken by the
        # sandbox's ordinary close of the connection this proxy is shutting.
        ending: list[tuple[int, str]] = []

        async with anyio.create_task_group() as group:

            async def from_browser() -> None:
                while True:
                    message: Message = await receive()
                    if message["type"] == "websocket.disconnect":
                        group.cancel_scope.cancel()
                        return
                    data = message.get("text")
                    if data is None:
                        data = message.get("bytes")
                    if data is not None:
                        try:
                            await connection.send(data)
                        except ConnectionClosed:
                            return

            async def from_sandbox() -> None:
                try:
                    async for data in connection:
                        key = "text" if isinstance(data, str) else "bytes"
                        await send({"type": "websocket.send", key: data})
                except ConnectionClosed:
                    # An abrupt end; the close code below says how it ended.
                    pass
                code = connection.close_code or 1000
                ending.append(
                    (1011 if code in _RESERVED_CLOSE else code, connection.close_reason or "")
                )
                group.cancel_scope.cancel()

            async def recheck() -> None:
                while True:
                    await anyio.sleep(RECHECK_SECONDS)
                    result = await self._authorize(token, "session", preview_id, fresh=True)
                    if isinstance(result, str):
                        ending.append((4403, "Preview refused"))
                        group.cancel_scope.cancel()
                        return

            group.start_soon(from_browser)
            group.start_soon(from_sandbox)
            group.start_soon(recheck)

        if ending:
            code, reason = ending[0]
            # The browser may already have gone away.
            with suppress(OSError, RuntimeError):
                await send({"type": "websocket.close", "code": code, "reason": reason})
