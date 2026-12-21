"""The preview hosts (#3184): entry, the cookie, rechecks and the relay.

The proxy is driven as the ASGI app it is. sandboxd's relay is an httpx mock
for HTTP and a real local WebSocket server for the socket relay, so the
upgrade, subprotocols and close codes go through the library that carries
them in production.
"""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any, Literal
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import anyio
import httpx
import pytest
from starlette.types import Message
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from app.core import maintenance
from app.core.config import settings
from app.core.exceptions import ConflictError
from app.core.security import (
    SandboxPreviewClaim,
    create_sandbox_preview_token,
    read_sandbox_preview_token,
)
from app.services.sandbox_preview import proxy
from app.services.sandbox_preview.proxy import COOKIE, SandboxPreviewProxy
from app.services.sandbox_preview.remote import PreviewUpstream
from app.services.sandbox_preview.service import AuthorizedPreview

pytestmark = pytest.mark.anyio

SITE = "https://preview.example.net"


@pytest.fixture(autouse=True)
def preview_site(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SANDBOX_PREVIEW_BASE_URL", SITE)
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://app.example.com/")
    monkeypatch.setattr(maintenance, "_verdict", AsyncMock(return_value=(False, None)))


def _claim(preview_id: UUID) -> SandboxPreviewClaim:
    return SandboxPreviewClaim(
        preview_id=preview_id,
        user_id=uuid4(),
        organization_id=uuid4(),
        session_id=uuid4(),
        mfa_verified=True,
    )


def _token(preview_id: UUID, kind: Literal["entry", "session"] = "session") -> str:
    return create_sandbox_preview_token(
        _claim(preview_id), kind=kind, expires_at=datetime.now(UTC) + timedelta(minutes=5)
    )


class _Body(httpx.AsyncByteStream):
    """A body sandboxd streams; `content=` would be read ahead, which a socket is not."""

    def __init__(self, content: bytes = b"") -> None:
        self.content = content

    async def __aiter__(self) -> AsyncIterator[bytes]:
        if self.content:
            yield self.content


def _answer(status: int, *, headers: Any = None, content: bytes = b"") -> httpx.Response:
    return httpx.Response(status, headers=headers, stream=_Body(content))


class Access:
    """`SandboxPreviewService.authorize`, answering what the test sets."""

    def __init__(self, base_url: str = "http://sandboxd:8080") -> None:
        self.upstream = PreviewUpstream(
            base_url=base_url, token="sandbox-secret", session_id="sess", remote_id="reg"
        )
        self.refusal: str | None = None
        self.path = "/dashboard?tab=1"
        self.calls = 0

    async def authorize(self, claim: SandboxPreviewClaim) -> AuthorizedPreview:
        self.calls += 1
        if self.refusal is not None:
            raise ConflictError(message=self.refusal)
        return AuthorizedPreview(
            upstream=self.upstream,
            path=self.path,
            expires_at=datetime.now(UTC) + timedelta(minutes=30),
        )


@pytest.fixture
def access(monkeypatch: pytest.MonkeyPatch) -> Access:
    state = Access()

    @asynccontextmanager
    async def session() -> AsyncIterator[MagicMock]:
        yield MagicMock()

    monkeypatch.setattr(proxy, "get_db_context", session)
    monkeypatch.setattr(proxy, "SandboxPreviewService", lambda _db: state)
    return state


@pytest.fixture
def sandboxd(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[Callable[[httpx.Request], httpx.Response]], list[httpx.Request]]:
    def install(handler: Callable[[httpx.Request], httpx.Response]) -> list[httpx.Request]:
        seen: list[httpx.Request] = []

        async def answer(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            # Read the body the proxy streams, as sandboxd would.
            await request.aread()
            return handler(request)

        client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
        monkeypatch.setattr(proxy, "relay_client", lambda: client)
        return seen

    return install


def _browser(preview_id: UUID, app: Any = None) -> httpx.AsyncClient:
    inner = app or AsyncMock()
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=SandboxPreviewProxy(inner)),
        base_url=f"https://{preview_id.hex}.preview.example.net",
    )


class TestOtherHosts:
    async def test_the_console_passes_through(self) -> None:
        inner = AsyncMock()
        app = SandboxPreviewProxy(inner)
        scope = {"type": "http", "headers": [(b"host", b"app.example.com")], "path": "/"}
        await app(scope, AsyncMock(), AsyncMock())
        inner.assert_awaited_once()

    async def test_lifespan_passes_through(self) -> None:
        inner = AsyncMock()
        await SandboxPreviewProxy(inner)({"type": "lifespan"}, AsyncMock(), AsyncMock())
        inner.assert_awaited_once()


class TestEntry:
    async def test_an_entry_token_becomes_this_hosts_cookie(self, access: Access) -> None:
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            response = await browser.get(
                "/__agenticos/enter", params={"token": _token(preview_id, "entry")}
            )

        assert response.status_code == 303
        assert response.headers["location"] == "/dashboard?tab=1"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert response.headers["content-security-policy"] == (
            "frame-ancestors https://app.example.com"
        )
        cookie = response.headers["set-cookie"]
        for attribute in ("Path=/", "Secure", "HttpOnly", "SameSite=None", "Partitioned"):
            assert attribute in cookie
        session = cookie.split(";")[0].removeprefix(f"{COOKIE}=")
        assert read_sandbox_preview_token(session, "session") is not None

    async def test_a_unicode_path_is_sent_encoded(self, access: Access) -> None:
        # A `Location` header is bytes a browser reads as ASCII; a raw `日本語`
        # would fail to encode and lose the whole answer.
        access.path = "/日本語?q=ą"
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            response = await browser.get(
                "/__agenticos/enter", params={"token": _token(preview_id, "entry")}
            )
        assert response.status_code == 303
        assert response.headers["location"] == "/%E6%97%A5%E6%9C%AC%E8%AA%9E?q=%C4%85"

    @pytest.mark.parametrize(
        ("params", "said"),
        [
            ({}, "link is incomplete"),
            ({"token": "nonsense"}, "link has expired"),
        ],
    )
    async def test_a_bad_entry_link_shows_a_page(
        self, access: Access, params: dict[str, str], said: str
    ) -> None:
        async with _browser(uuid4()) as browser:
            response = await browser.get("/__agenticos/enter", params=params)
        assert response.status_code == 403 and said in response.text
        assert (
            "frame-ancestors https://app.example.com" in response.headers["content-security-policy"]
        )

    async def test_another_previews_token_does_not_open_this_one(self, access: Access) -> None:
        async with _browser(uuid4()) as browser:
            response = await browser.get(
                "/__agenticos/enter", params={"token": _token(uuid4(), "entry")}
            )
        assert response.status_code == 403 and access.calls == 0

    async def test_a_refused_entry_names_the_reason(self, access: Access) -> None:
        access.refusal = "This preview was closed."
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            response = await browser.get(
                "/__agenticos/enter", params={"token": _token(preview_id, "entry")}
            )
        assert response.status_code == 403 and "This preview was closed." in response.text


async def _asgi(
    scope_type: Literal["http", "websocket"], preview_id: UUID, raw_path: bytes
) -> list[dict[str, Any]]:
    """One request with its path exactly as a client sent it; httpx would resolve dots."""
    sent: list[dict[str, Any]] = []
    messages = iter(
        [{"type": "http.request", "body": b""}]
        if scope_type == "http"
        else [{"type": "websocket.connect"}]
    )
    scope = {
        "type": scope_type,
        "method": "GET",
        "path": raw_path.decode("latin-1"),
        "raw_path": raw_path,
        "query_string": b"",
        "headers": [
            (b"host", f"{preview_id.hex}.preview.example.net".encode()),
            (b"cookie", f"{COOKIE}={_token(preview_id)}".encode()),
        ],
    }

    async def receive() -> Message:
        # A server holds the connection open once the request is read.
        for message in messages:
            return message
        await anyio.sleep_forever()
        raise AssertionError  # pragma: no cover

    async def send(message: Message) -> None:
        sent.append(dict(message))

    await SandboxPreviewProxy(AsyncMock())(scope, receive, send)
    return sent


class TestGuards:
    @pytest.mark.parametrize(
        "raw_path",
        [
            b"/a/../../../../../sessions/other/exec",
            b"/%2e%2e/%2E%2E/sessions/other/exec",
            b"/..%2f..%2fsessions",
            b"/a/..%5c..%5cx",
            b"/./x",
        ],
    )
    async def test_a_path_that_climbs_is_refused(
        self, access: Access, sandboxd, raw_path: bytes
    ) -> None:
        # The relay appends the path to sandboxd's preview route, and httpx
        # resolves `..`: a climbing path would reach the rest of sandboxd's API
        # with the connection's token.
        seen = sandboxd(lambda _: _answer(200))
        sent = await _asgi("http", uuid4(), raw_path)
        assert sent[0]["status"] == 400 and b"not allowed" in sent[1]["body"]
        assert seen == [] and access.calls == 0

    async def test_a_socket_that_climbs_is_refused(self, access: Access) -> None:
        sent = await _asgi("websocket", uuid4(), b"/../../sessions/other/ws")
        assert sent == [{"type": "websocket.close", "code": 4400}]
        assert access.calls == 0

    async def test_an_address_outside_the_preview_is_never_sent(
        self, access: Access, sandboxd, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The last check before the token is attached, should the first miss one.
        monkeypatch.setattr(proxy, "_climbs", lambda _scope: False)
        seen = sandboxd(lambda _: _answer(200))
        sent = await _asgi("http", uuid4(), b"/a/../../../../../sessions/other/exec")
        assert sent[0]["status"] == 400 and b"not part of this preview" in sent[1]["body"]
        assert seen == []

    async def test_a_socket_outside_the_preview_is_never_opened(
        self, access: Access, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(proxy, "_climbs", lambda _scope: False)
        connect = AsyncMock()
        monkeypatch.setattr(proxy, "_connect_without_redirects", connect)
        sent = await _asgi("websocket", uuid4(), b"/../../sessions/other/ws")
        assert sent == [{"type": "websocket.close", "code": 4400}]
        connect.assert_not_called()

    async def test_dots_inside_a_name_are_relayed(self, access: Access, sandboxd) -> None:
        seen = sandboxd(lambda _: _answer(200))
        sent = await _asgi("http", uuid4(), b"/node_modules/.vite/deps/app..js")
        assert sent[0]["status"] == 200
        assert seen[0].url.raw_path == (
            b"/sessions/sess/previews/reg/http/node_modules/.vite/deps/app..js"
        )

    async def test_maintenance_closes_preview_hosts(self, access: Access, monkeypatch) -> None:
        monkeypatch.setattr(maintenance, "_verdict", AsyncMock(return_value=(True, None)))
        sent = await _asgi("http", uuid4(), b"/")
        assert sent[0]["status"] == 503 and b"maintenance" in sent[1]["body"]
        assert await _asgi("websocket", uuid4(), b"/") == [
            {"type": "websocket.close", "code": 1013}
        ]
        assert access.calls == 0

    async def test_an_unreadable_switch_closes_nothing(
        self, access: Access, sandboxd, monkeypatch
    ) -> None:
        monkeypatch.setattr(maintenance, "_verdict", AsyncMock(side_effect=RuntimeError("redis")))
        sandboxd(lambda _: _answer(200))
        assert (await _asgi("http", uuid4(), b"/"))[0]["status"] == 200

    async def test_a_websocket_that_leaves_before_connecting_gets_nothing(
        self, monkeypatch
    ) -> None:
        monkeypatch.setattr(maintenance, "_verdict", AsyncMock(return_value=(True, None)))
        sent: list[dict[str, Any]] = []

        async def receive() -> Message:
            return {"type": "websocket.disconnect"}

        async def send(message: Message) -> None:
            sent.append(dict(message))

        scope = {
            "type": "websocket",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [(b"host", f"{uuid4().hex}.preview.example.net".encode())],
        }
        await SandboxPreviewProxy(AsyncMock())(scope, receive, send)
        assert sent == []


class TestRelay:
    async def test_a_header_the_app_sent_in_utf8_is_passed_on_unchanged(
        self, access: Access, sandboxd
    ) -> None:
        disposition = 'attachment; filename="文档.txt"'.encode()
        sandboxd(lambda _: _answer(200, headers=[(b"content-disposition", disposition)]))
        sent = await _asgi("http", uuid4(), b"/download")
        assert sent[0]["status"] == 200
        assert (b"content-disposition", disposition) in sent[0]["headers"]

    async def test_a_request_reaches_sandboxd_without_the_browsers_credentials(
        self, access: Access, sandboxd
    ) -> None:
        seen = sandboxd(
            lambda _: _answer(
                200,
                headers=[
                    ("content-type", "text/javascript"),
                    ("x-sandbox-session", "internal"),
                    ("set-cookie", "theme=dark; Path=/"),
                    ("set-cookie", "track=1; Domain=example.net; Path=/"),
                    ("set-cookie", f"{COOKIE}=forged; Path=/; Secure"),
                ],
                content=b"export default 1",
            )
        )
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            browser.cookies.set(
                COOKIE, _token(preview_id), domain=f"{preview_id.hex}.preview.example.net"
            )
            response = await browser.get(
                "/src/main.ts",
                params={"t": "1"},
                headers={
                    "Authorization": "Bearer console",
                    "X-Forwarded-For": "1.2.3.4",
                    "X-Sandbox-Token": "forged",
                    settings.API_KEY_HEADER: "sk-console",
                    "Accept": "text/javascript",
                },
            )

        assert response.status_code == 200 and response.content == b"export default 1"
        sent = seen[0]
        assert (
            str(sent.url) == "http://sandboxd:8080/sessions/sess/previews/reg/http/src/main.ts?t=1"
        )
        assert sent.headers["x-sandbox-token"] == "sandbox-secret"
        assert sent.headers["accept"] == "text/javascript"
        for dropped in ("authorization", "cookie", "x-forwarded-for", settings.API_KEY_HEADER):
            assert dropped not in sent.headers
        assert "x-sandbox-session" not in response.headers
        assert response.headers.get_list("set-cookie") == ["theme=dark; Path=/"]
        assert response.headers["content-security-policy"] == (
            "frame-ancestors https://app.example.com"
        )
        assert response.headers.get_list("cross-origin-resource-policy") == ["same-origin"]

    async def test_the_app_cannot_share_its_files_with_other_origins(
        self, access: Access, sandboxd
    ) -> None:
        sandboxd(lambda _: _answer(200, headers={"Cross-Origin-Resource-Policy": "cross-origin"}))
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            response = await browser.get("/", headers={"Cookie": f"{COOKIE}={_token(preview_id)}"})
        assert response.headers.get_list("cross-origin-resource-policy") == ["same-origin"]

    async def test_a_positive_answer_is_reused_briefly(self, access: Access, sandboxd) -> None:
        sandboxd(lambda _: _answer(204))
        preview_id = uuid4()
        token = _token(preview_id)
        async with _browser(preview_id) as browser:
            for _ in range(3):
                await browser.get("/", headers={"Cookie": f"{COOKIE}={token}"})
        assert access.calls == 1

    async def test_the_cache_is_bounded(
        self, access: Access, sandboxd, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(proxy, "_CACHE_LIMIT", 1)
        sandboxd(lambda _: _answer(204))
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            for _ in range(2):
                await browser.get("/", headers={"Cookie": f"{COOKIE}={_token(preview_id)}"})
        assert access.calls == 2

    async def test_a_body_is_streamed_to_sandboxd(self, access: Access, sandboxd) -> None:
        seen = sandboxd(lambda request: _answer(201, content=request.content))
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            response = await browser.post(
                "/api/todos",
                json={"title": "milk"},
                headers={"Cookie": f"{COOKIE}={_token(preview_id)}"},
            )
        assert response.status_code == 201 and json.loads(response.content) == {"title": "milk"}
        assert seen[0].method == "POST"

    async def test_an_upload_past_the_limit_is_refused(
        self, access: Access, sandboxd, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(proxy, "MAX_BODY_BYTES", 4)
        sandboxd(lambda request: _answer(201, content=request.content))
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            response = await browser.post(
                "/upload",
                content=b"too many bytes",
                headers={"Cookie": f"{COOKIE}={_token(preview_id)}"},
            )
        assert response.status_code == 413

    @pytest.mark.parametrize(
        ("location", "kept"),
        [
            ("/login", "/login"),
            ("http://localhost:5173/login?next=1", "/login?next=1"),
            ("http://0.0.0.0:3000", "/"),
            ("PREVIEW/home", "/home"),
            # A path starting `//` is read as a host by the browser.
            ("http://localhost:5173//evil.example/x", "/evil.example/x"),
        ],
    )
    async def test_a_redirect_stays_on_the_preview(
        self, access: Access, sandboxd, location: str, kept: str
    ) -> None:
        preview_id = uuid4()
        own = f"https://{preview_id.hex}.preview.example.net"
        sandboxd(lambda _: _answer(302, headers={"location": location.replace("PREVIEW", own)}))
        async with _browser(preview_id) as browser:
            response = await browser.get("/", headers={"Cookie": f"{COOKIE}={_token(preview_id)}"})
        assert response.status_code == 302 and response.headers["location"] == kept

    @pytest.mark.parametrize("location", ["https://evil.example/x", "/\\evil.example/x"])
    async def test_a_redirect_to_another_site_is_refused(
        self, access: Access, sandboxd, location: str
    ) -> None:
        # A browser reads `/\\evil.example` as `//evil.example`.
        sandboxd(lambda _: _answer(302, headers={"location": location}))
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            response = await browser.get("/", headers={"Cookie": f"{COOKIE}={_token(preview_id)}"})
        assert response.status_code == 502 and "another site (evil.example)" in response.text

    async def test_sandboxds_own_refusal_is_not_the_apps_page(
        self, access: Access, sandboxd
    ) -> None:
        sandboxd(
            lambda _: _answer(
                404, headers={"x-sandbox-preview-error": "stopped"}, content=b"internal detail"
            )
        )
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            response = await browser.get("/", headers={"Cookie": f"{COOKIE}={_token(preview_id)}"})
        assert response.status_code == 502
        assert "This preview is stopped." in response.text
        assert "internal detail" not in response.text

    async def test_an_unreachable_sandbox_is_a_page(self, access: Access, sandboxd) -> None:
        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        sandboxd(refuse)
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            response = await browser.get("/", headers={"Cookie": f"{COOKIE}={_token(preview_id)}"})
        assert response.status_code == 502 and "did not answer" in response.text

    async def test_a_response_cut_short_ends_the_body(self, access: Access, sandboxd) -> None:
        class Broken(httpx.AsyncByteStream):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                yield b"partial"
                raise httpx.ReadError("gone")

        sandboxd(lambda _: httpx.Response(200, stream=Broken()))
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            response = await browser.get("/", headers={"Cookie": f"{COOKIE}={_token(preview_id)}"})
        assert response.content == b"partial"

    @pytest.mark.parametrize(("origin", "status"), [("https://evil.example", 403), (None, 204)])
    async def test_another_site_cannot_call_the_preview(
        self, access: Access, sandboxd, origin: str | None, status: int
    ) -> None:
        # The cookie is SameSite=None, so a page elsewhere could send it.
        sandboxd(lambda _: _answer(204))
        preview_id = uuid4()
        headers = {
            "Cookie": f"{COOKIE}={_token(preview_id)}",
            "Origin": origin or f"https://{preview_id.hex}.preview.example.net",
        }
        async with _browser(preview_id) as browser:
            response = await browser.post("/api", headers=headers)
        assert response.status_code == status
        if status == 403:
            assert "Another site" in response.text and access.calls == 0

    @pytest.mark.parametrize(
        ("site", "mode", "status"),
        [
            ("same-site", "no-cors", 403),
            ("cross-site", "cors", 403),
            ("same-site", "navigate", 204),
            ("cross-site", "navigate", 204),
            ("same-origin", "no-cors", 204),
            ("none", "navigate", 204),
            (None, None, 204),
        ],
        ids=[
            "other-preview-script",
            "other-site-fetch",
            "other-preview-link",
            "console-frame",
            "own-script",
            "typed-address",
            "no-metadata",
        ],
    )
    async def test_another_preview_cannot_load_its_files(
        self, access: Access, sandboxd, site: str | None, mode: str | None, status: int
    ) -> None:
        # `<script src>` from another preview sends the cookie and no Origin.
        sandboxd(lambda _: _answer(204))
        preview_id = uuid4()
        headers = {"Cookie": f"{COOKIE}={_token(preview_id)}"}
        if site is not None and mode is not None:
            headers |= {"Sec-Fetch-Site": site, "Sec-Fetch-Mode": mode}
        async with _browser(preview_id) as browser:
            response = await browser.get("/assets/app.js", headers=headers)
        assert response.status_code == status
        if status == 403:
            assert "cannot load this preview" in response.text and access.calls == 0

    @pytest.mark.parametrize("allowed", [True, False])
    async def test_a_long_response_is_rechecked(
        self, access: Access, sandboxd, monkeypatch: pytest.MonkeyPatch, allowed: bool
    ) -> None:
        # An event stream can outlive the preview; it stops once access is gone.
        monkeypatch.setattr(proxy, "RECHECK_SECONDS", 0)

        class Chunks(httpx.AsyncByteStream):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                yield b"a"
                yield b"b"

        def answer(_: httpx.Request) -> httpx.Response:
            if not allowed:
                access.refusal = "This preview was closed."
            return httpx.Response(200, stream=Chunks())

        sandboxd(answer)
        preview_id = uuid4()
        async with _browser(preview_id) as browser:
            response = await browser.get(
                "/events", headers={"Cookie": f"{COOKIE}={_token(preview_id)}"}
            )
        assert response.content == (b"ab" if allowed else b"")
        assert access.calls == (3 if allowed else 2)

    async def test_the_apps_own_cookies_do_not_hide_the_proxys(
        self, access: Access, sandboxd
    ) -> None:
        sandboxd(lambda _: _answer(204))
        preview_id = uuid4()
        # Request-header names `SimpleCookie` would read as attributes, and a stray quote.
        cookie = f'expires=soon; path=x; theme="dark; {COOKIE}={_token(preview_id)}'
        async with _browser(preview_id) as browser:
            response = await browser.get("/", headers={"Cookie": cookie})
        assert response.status_code == 204

    async def test_a_browser_leaving_mid_upload_ends_the_body(
        self, access: Access, sandboxd
    ) -> None:
        seen = sandboxd(lambda request: _answer(201, content=request.content))
        preview_id = uuid4()
        messages = iter(
            [
                {"type": "http.request", "body": b"half", "more_body": True},
                {"type": "http.disconnect"},
            ]
        )
        sent: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            # A server repeats the disconnect to every later read.
            return next(messages, {"type": "http.disconnect"})

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/upload",
            "raw_path": b"/upload",
            "query_string": b"",
            "headers": [
                (b"host", f"{preview_id.hex}.preview.example.net".encode()),
                (b"cookie", f"{COOKIE}={_token(preview_id)}".encode()),
                (b"transfer-encoding", b"chunked"),
            ],
        }
        await SandboxPreviewProxy(AsyncMock())(scope, receive, send)
        assert seen[0].content == b"half" and sent[0]["status"] == 201

    @pytest.mark.parametrize("cookie", [None, "theme=dark", f"{COOKIE}"])
    async def test_without_the_cookie_nothing_is_relayed(
        self, access: Access, sandboxd, cookie: str | None
    ) -> None:
        seen = sandboxd(lambda _: _answer(200))
        headers = {"Cookie": cookie} if cookie else {}
        async with _browser(uuid4()) as browser:
            response = await browser.get("/", headers=headers)
        assert response.status_code == 401 and seen == []

    async def test_a_refused_cookie_is_forgotten(self, access: Access, sandboxd) -> None:
        sandboxd(lambda _: _answer(204))
        preview_id = uuid4()
        token = _token(preview_id)
        async with _browser(preview_id) as browser:
            await browser.get("/", headers={"Cookie": f"{COOKIE}={token}"})
            access.refusal = "This preview was closed."
            # Still cached: a positive answer is reused for its few seconds.
            assert (
                await browser.get("/", headers={"Cookie": f"{COOKIE}={token}"})
            ).status_code == 204
            proxy_app = browser._transport.app  # type: ignore[attr-defined]  # httpx.ASGITransport keeps it
            proxy_app._authorized.clear()
            response = await browser.get("/", headers={"Cookie": f"{COOKIE}={token}"})
        assert response.status_code == 403 and "This preview was closed." in response.text


class Socket:
    """One browser WebSocket, driven against the proxy through ASGI messages."""

    def __init__(
        self,
        preview_id: UUID,
        cookie: str | None,
        subprotocols: list[str],
        origin: bytes | None = None,
    ) -> None:
        headers = [(b"host", f"{preview_id.hex}.preview.example.net".encode())]
        if cookie is not None:
            headers.append((b"cookie", f"{COOKIE}={cookie}".encode()))
        if origin is not None:
            headers.append((b"origin", origin))
        self.scope = {
            "type": "websocket",
            "path": "/__vite_hmr",
            "raw_path": b"/__vite_hmr",
            "query_string": b"token=abc",
            "headers": headers,
            "subprotocols": subprotocols,
        }
        self.inbox, self._inbox_out = anyio.create_memory_object_stream[dict[str, Any]](16)
        self._outbox_in, self.outbox = anyio.create_memory_object_stream[dict[str, Any]](16)

    async def receive(self) -> dict[str, Any]:
        return await self._inbox_out.receive()

    async def send(self, message: dict[str, Any]) -> None:
        await self._outbox_in.send(message)


@asynccontextmanager
async def _sandbox_socket(
    handler: Callable[[ServerConnection], Any], subprotocols: list[str] | None = None
) -> AsyncIterator[str]:
    """A local server standing in for sandboxd's relay; a test that hangs fails instead."""
    with anyio.fail_after(5):
        async with serve(handler, "127.0.0.1", 0, subprotocols=subprotocols) as server:
            port = next(iter(server.sockets)).getsockname()[1]
            yield f"http://127.0.0.1:{port}"


class TestWebSocket:
    async def _run(
        self, socket: Socket, base_url: str | None, access: Access
    ) -> SandboxPreviewProxy:
        if base_url is not None:
            access.upstream = PreviewUpstream(
                base_url=base_url, token="sandbox-secret", session_id="sess", remote_id="reg"
            )
        app = SandboxPreviewProxy(AsyncMock())
        await app(socket.scope, socket.receive, socket.send)
        return app

    async def test_messages_go_both_ways_until_the_browser_leaves(self, access: Access) -> None:
        seen: dict[str, Any] = {}

        async def echo(connection: ServerConnection) -> None:
            seen["path"] = connection.request.path
            seen["token"] = connection.request.headers.get("X-Sandbox-Token")
            async for message in connection:
                await connection.send(message)

        preview_id = uuid4()
        socket = Socket(preview_id, _token(preview_id), ["vite-hmr"])
        async with (
            _sandbox_socket(echo, ["vite-hmr"]) as base_url,
            anyio.create_task_group() as group,
        ):
            group.start_soon(self._run, socket, base_url, access)
            await socket.inbox.send({"type": "websocket.connect"})
            accepted = await socket.outbox.receive()
            await socket.inbox.send({"type": "websocket.receive", "text": "ping"})
            text = await socket.outbox.receive()
            await socket.inbox.send({"type": "websocket.receive", "bytes": b"\x01"})
            binary = await socket.outbox.receive()
            await socket.inbox.send({"type": "websocket.receive"})
            await socket.inbox.send({"type": "websocket.disconnect", "code": 1000})

        assert accepted == {"type": "websocket.accept", "subprotocol": "vite-hmr"}
        assert text == {"type": "websocket.send", "text": "ping"}
        assert binary == {"type": "websocket.send", "bytes": b"\x01"}
        assert seen == {
            "path": "/sessions/sess/previews/reg/ws/__vite_hmr?token=abc",
            "token": "sandbox-secret",
        }

    async def test_a_redirect_from_the_sandbox_is_not_followed(self, access: Access) -> None:
        # A followed redirect would carry X-Sandbox-Token to wherever it points.
        reached: list[str | None] = []

        async def record(connection: ServerConnection) -> None:
            assert connection.request is not None
            reached.append(connection.request.headers.get("X-Sandbox-Token"))

        async with serve(record, "127.0.0.1", 0) as elsewhere:
            target = f"ws://127.0.0.1:{next(iter(elsewhere.sockets)).getsockname()[1]}/"

            def redirect(connection: ServerConnection, _request: Any) -> Any:
                response = connection.respond(HTTPStatus.FOUND, "")
                response.headers["Location"] = target
                return response

            async with serve(record, "127.0.0.1", 0, process_request=redirect) as server:
                base_url = f"http://127.0.0.1:{next(iter(server.sockets)).getsockname()[1]}"
                preview_id = uuid4()
                socket = Socket(preview_id, _token(preview_id), [])
                with anyio.fail_after(5):
                    async with anyio.create_task_group() as group:
                        group.start_soon(self._run, socket, base_url, access)
                        await socket.inbox.send({"type": "websocket.connect"})
                        closed = await socket.outbox.receive()
        assert closed["code"] == 1011 and reached == []

    async def test_another_site_cannot_open_a_socket(self, access: Access) -> None:
        preview_id = uuid4()
        socket = Socket(preview_id, _token(preview_id), [], origin=b"https://evil.example")
        with anyio.fail_after(5):
            async with anyio.create_task_group() as group:
                group.start_soon(self._run, socket, None, access)
                await socket.inbox.send({"type": "websocket.connect"})
                closed = await socket.outbox.receive()
        assert closed["type"] == "websocket.close" and closed["code"] == 4400
        assert access.calls == 0

    async def test_the_sandbox_closing_closes_the_browser(self, access: Access) -> None:
        async def leave(connection: ServerConnection) -> None:
            await connection.close(4000, "bye")

        preview_id = uuid4()
        socket = Socket(preview_id, _token(preview_id), [])
        async with _sandbox_socket(leave) as base_url, anyio.create_task_group() as group:
            group.start_soon(self._run, socket, base_url, access)
            await socket.inbox.send({"type": "websocket.connect"})
            accepted = await socket.outbox.receive()
            closed = await socket.outbox.receive()

        assert accepted["subprotocol"] is None
        assert closed == {"type": "websocket.close", "code": 4000, "reason": "bye"}

    async def test_a_sandbox_that_drops_is_an_abnormal_close(self, access: Access) -> None:
        async def drop(connection: ServerConnection) -> None:
            connection.transport.abort()

        preview_id = uuid4()
        socket = Socket(preview_id, _token(preview_id), [])
        async with _sandbox_socket(drop) as base_url, anyio.create_task_group() as group:
            group.start_soon(self._run, socket, base_url, access)
            await socket.inbox.send({"type": "websocket.connect"})
            await socket.outbox.receive()
            closed = await socket.outbox.receive()
        assert closed["code"] == 1011

    async def test_a_browser_message_racing_the_sandboxs_close_is_dropped(self) -> None:
        left = anyio.Event()

        class Closing:
            """A connection whose sandbox side closes as the browser speaks."""

            close_code = None
            close_reason = None

            async def send(self, data: str | bytes) -> None:
                left.set()
                raise ConnectionClosed(None, None)

            def __aiter__(self) -> Closing:
                return self

            async def __anext__(self) -> str:
                await left.wait()
                raise StopAsyncIteration

        socket = Socket(uuid4(), None, [])
        await socket.inbox.send({"type": "websocket.receive", "text": "late"})
        with anyio.fail_after(5):
            await SandboxPreviewProxy(AsyncMock())._pump(
                socket.receive,
                socket.send,
                Closing(),
                "token",
                uuid4(),  # type: ignore[arg-type]  # a stand-in for websockets' ClientConnection
            )
        assert await socket.outbox.receive() == {
            "type": "websocket.close",
            "code": 1000,
            "reason": "",
        }

    async def test_a_revoked_preview_closes_the_socket(
        self, access: Access, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(proxy, "RECHECK_SECONDS", 0.01)

        async def hold(connection: ServerConnection) -> None:
            await connection.wait_closed()

        preview_id = uuid4()
        socket = Socket(preview_id, _token(preview_id), [])
        async with _sandbox_socket(hold) as base_url, anyio.create_task_group() as group:
            group.start_soon(self._run, socket, base_url, access)
            await socket.inbox.send({"type": "websocket.connect"})
            await socket.outbox.receive()
            await anyio.sleep(0.05)
            access.refusal = "This preview was closed."
            closed = await socket.outbox.receive()
        assert closed == {"type": "websocket.close", "code": 4403, "reason": "Preview refused"}

    async def test_a_closed_browser_does_not_fail_the_close(self, access: Access) -> None:
        async def leave(connection: ServerConnection) -> None:
            await connection.close()

        preview_id = uuid4()
        socket = Socket(preview_id, _token(preview_id), [])
        sent: list[dict[str, Any]] = []

        async def send(message: dict[str, Any]) -> None:
            if message["type"] == "websocket.close":
                raise RuntimeError("the browser already went away")
            sent.append(message)

        async with _sandbox_socket(leave) as base_url:
            access.upstream = PreviewUpstream(
                base_url=base_url, token="sandbox-secret", session_id="sess", remote_id="reg"
            )
            await socket.inbox.send({"type": "websocket.connect"})
            await SandboxPreviewProxy(AsyncMock())(socket.scope, socket.receive, send)
        assert sent[0]["type"] == "websocket.accept"

    @pytest.mark.parametrize("refused", ["no cookie", "refused"])
    async def test_a_refused_socket_is_closed_before_it_opens(
        self, access: Access, refused: str
    ) -> None:
        preview_id = uuid4()
        if refused == "refused":
            access.refusal = "This preview was closed."
        socket = Socket(preview_id, None if refused == "no cookie" else _token(preview_id), [])
        await socket.inbox.send({"type": "websocket.connect"})
        await self._run(socket, None, access)
        assert await socket.outbox.receive() == {
            "type": "websocket.close",
            "code": 4403,
            "reason": "Preview refused",
        }

    async def test_an_unreachable_sandbox_closes_the_socket(self, access: Access) -> None:
        preview_id = uuid4()
        socket = Socket(preview_id, _token(preview_id), [])
        await socket.inbox.send({"type": "websocket.connect"})
        await self._run(socket, "http://127.0.0.1:1", access)
        closed = await socket.outbox.receive()
        assert closed["code"] == 1011

    async def test_anything_but_a_connect_is_ignored(self, access: Access) -> None:
        socket = Socket(uuid4(), None, [])
        await socket.inbox.send({"type": "websocket.disconnect"})
        await self._run(socket, None, access)
        assert access.calls == 0
