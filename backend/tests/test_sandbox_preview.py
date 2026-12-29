"""Sandbox previews (#3184): the setting, the tokens, sandboxd, access and the tool.

The proxy has its own file, `test_sandbox_preview_proxy.py`.
"""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import ANY, AsyncMock, MagicMock
from uuid import UUID, uuid4

import anyio
import anyio.lowlevel
import httpx
import jwt
import pytest
from pydantic import ValidationError as SettingsError
from pydantic_ai.workspaces import Workspace
from sqlalchemy.exc import IntegrityError

from app.agents.capabilities.sandbox import SANDBOX_PREVIEW_RESOURCE, SandboxConfig
from app.agents.capabilities.sandbox._capability import build_workspace
from app.agents.capabilities.sandbox._preview import preview_tools
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.core.config import Settings, settings
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    ConfigurationError,
    ConflictError,
    ExternalServiceError,
    NotFoundError,
)
from app.core.permissions import AuthContext
from app.core.security import (
    SandboxPreviewClaim,
    create_sandbox_preview_token,
    read_sandbox_preview_token,
)
from app.services import agent_registry
from app.services.sandbox_preview import origin, remote, run_port, service
from app.services.sandbox_preview.remote import (
    PreviewsUnsupportedError,
    PreviewUpstream,
    RemoteCapabilities,
    RemotePreview,
)
from app.services.sandbox_preview.service import (
    PreviewTarget,
    SandboxPreviewService,
    effective_state,
    settle,
)

pytestmark = pytest.mark.anyio

SITE = "https://preview.example.net"


@pytest.fixture(autouse=True)
def preview_site(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SANDBOX_PREVIEW_BASE_URL", SITE)


def _connection(kind: str = "docker", base_url: str | None = "http://sandboxd:8080") -> Any:
    return SimpleNamespace(
        row=SimpleNamespace(id=uuid4(), base_url=base_url), token="sandbox-secret", kind=kind
    )


def _ctx(**changes: Any) -> AuthContext:
    return AuthContext(user_id=uuid4(), organization_id=uuid4(), role="member", **changes)


def _row(**changes: Any) -> Any:
    now = datetime.now(UTC)
    values: dict[str, Any] = {
        "id": uuid4(),
        "conversation_id": uuid4(),
        "agent_workspace_id": uuid4(),
        "remote_id": "reg-1",
        "title": "Todo app",
        "port": 5173,
        "path": "/",
        "state": "ready",
        "reason": None,
        "expires_at": now + timedelta(hours=1),
        "closed_at": None,
        "created_at": now,
        "updated_at": None,
    }
    values.update(changes)
    return SimpleNamespace(**values)


def _workspace(conversation_id: UUID, **changes: Any) -> Any:
    values: dict[str, Any] = {
        "id": uuid4(),
        "scope": "conversation",
        "backend": "service",
        "project_id": None,
        "conversation_id": conversation_id,
        "connection_id": uuid4(),
        "session_id": "sess-1",
        "scope_key": "conversation-scope",
    }
    values.update(changes)
    return SimpleNamespace(**values)


class TestTheSetting:
    def test_an_https_origin_is_kept_without_its_default_port(self) -> None:
        configured = Settings(SANDBOX_PREVIEW_BASE_URL="https://Preview.Example.NET:443/")
        assert configured.SANDBOX_PREVIEW_BASE_URL == "https://preview.example.net"

    def test_a_localhost_preview_may_be_http_on_its_port(self) -> None:
        configured = Settings(SANDBOX_PREVIEW_BASE_URL="http://preview.localhost:8000")
        assert configured.SANDBOX_PREVIEW_BASE_URL == "http://preview.localhost:8000"

    def test_empty_is_off(self) -> None:
        assert Settings(SANDBOX_PREVIEW_BASE_URL="  ").SANDBOX_PREVIEW_BASE_URL is None

    @pytest.mark.parametrize(
        "value",
        [
            "http://preview.example.net",
            "http://evillocalhost",
            "https://preview.example.net/apps",
            "https://preview.example.net?x=1",
            "https://user:pass@preview.example.net",
            "ftp://preview.localhost",
        ],
    )
    def test_anything_but_an_https_origin_is_refused(self, value: str) -> None:
        with pytest.raises(SettingsError, match="SANDBOX_PREVIEW_BASE_URL must be an origin"):
            Settings(SANDBOX_PREVIEW_BASE_URL=value)

    @pytest.mark.parametrize(
        ("preview", "console"),
        [
            ("https://app.example.com", "https://app.example.com"),
            ("https://p.app.example.com", "https://app.example.com"),
            ("https://example.com", "https://app.example.com"),
            # Siblings: a preview could set a cookie for the domain they share.
            ("https://preview.example.com", "https://console.example.com"),
            ("https://preview.example.co.uk", "https://console.example.co.uk"),
            ("https://preview.firma.com.pl", "https://firma.com.pl"),
        ],
    )
    def test_a_preview_site_overlapping_the_console_is_refused(
        self, preview: str, console: str
    ) -> None:
        with pytest.raises(SettingsError, match="registrable domain of its own"):
            Settings(SANDBOX_PREVIEW_BASE_URL=preview, FRONTEND_URL=console)

    def test_a_preview_site_beside_the_api_is_refused(self) -> None:
        with pytest.raises(SettingsError, match="registrable domain of its own"):
            Settings(
                SANDBOX_PREVIEW_BASE_URL="https://preview.example.com",
                FRONTEND_URL="https://console.example.net",
                PUBLIC_BASE_URL="https://api.example.com",
            )

    @pytest.mark.parametrize(
        ("preview", "console"),
        [
            ("https://preview.example.net", "https://console.example.com"),
            ("https://example-preview.co.uk", "https://example.co.uk"),
            # A private suffix: each name under github.io is a site of its own.
            ("https://previews.github.io", "https://console.github.io"),
            ("https://preview.example.net", "https://10.0.0.5"),
        ],
    )
    def test_a_preview_site_on_another_registrable_domain_is_kept(
        self, preview: str, console: str
    ) -> None:
        configured = Settings(
            SANDBOX_PREVIEW_BASE_URL=preview, FRONTEND_URL=console, PUBLIC_BASE_URL=console
        )
        assert preview == configured.SANDBOX_PREVIEW_BASE_URL

    def test_a_preview_site_beside_the_artifact_origin_is_refused(self) -> None:
        with pytest.raises(SettingsError, match="ARTIFACT_ORIGIN"):
            Settings(
                SANDBOX_PREVIEW_BASE_URL="https://preview.example.com",
                FRONTEND_URL="https://console.example.net",
                PUBLIC_BASE_URL="https://console.example.net",
                ARTIFACT_ORIGIN="https://pages.example.com",
            )

    @pytest.mark.parametrize(
        ("preview", "artifacts"),
        [
            ("https://preview.xn--bcher-kva.de", "https://pages.bücher.de"),
            ("https://preview.bücher.de", "https://pages.xn--bcher-kva.de"),
            ("https://Preview.Example.com.", "https://pages.example.com"),
        ],
    )
    def test_one_site_spelled_two_ways_is_still_one_site(
        self, preview: str, artifacts: str
    ) -> None:
        with pytest.raises(SettingsError, match="ARTIFACT_ORIGIN"):
            Settings(
                SANDBOX_PREVIEW_BASE_URL=preview,
                FRONTEND_URL="https://console.example.net",
                PUBLIC_BASE_URL="https://console.example.net",
                ARTIFACT_ORIGIN=artifacts,
            )

    def test_a_local_console_may_use_a_localhost_preview_site(self) -> None:
        configured = Settings(
            SANDBOX_PREVIEW_BASE_URL="http://preview.localhost:8000",
            FRONTEND_URL="http://localhost:3000",
            PUBLIC_BASE_URL="http://localhost:8000",
        )
        assert configured.SANDBOX_PREVIEW_BASE_URL is not None


class TestTokens:
    def _claim(self, session_id: UUID | None) -> SandboxPreviewClaim:
        return SandboxPreviewClaim(
            preview_id=uuid4(),
            user_id=uuid4(),
            organization_id=uuid4(),
            session_id=session_id,
            mfa_verified=session_id is not None,
        )

    @pytest.mark.parametrize("session_id", [uuid4(), None])
    def test_a_token_carries_its_claim_back(self, session_id: UUID | None) -> None:
        claim = self._claim(session_id)
        token = create_sandbox_preview_token(
            claim, kind="session", expires_at=datetime.now(UTC) + timedelta(minutes=1)
        )
        assert read_sandbox_preview_token(token, "session") == claim

    def test_an_entry_token_is_not_a_session(self) -> None:
        token = create_sandbox_preview_token(
            self._claim(None), kind="entry", expires_at=datetime.now(UTC) + timedelta(minutes=1)
        )
        assert read_sandbox_preview_token(token, "session") is None

    def test_a_token_missing_its_member_is_no_claim(self) -> None:
        token = jwt.encode(
            {
                "exp": datetime.now(UTC) + timedelta(minutes=1),
                "sub": str(uuid4()),
                "type": "sandbox_preview_entry",
            },
            settings.SECRET_KEY,
            algorithm=settings.ALGORITHM,
        )
        assert read_sandbox_preview_token(token, "entry") is None


class TestHosts:
    def test_a_preview_has_a_host_of_its_own(self) -> None:
        preview_id = uuid4()
        assert origin.preview_origin(preview_id) == f"https://{preview_id.hex}.preview.example.net"
        assert origin.preview_id_from_host(f"{preview_id.hex.upper()}.Preview.example.net") == (
            preview_id
        )

    @pytest.mark.parametrize(
        "host",
        ["preview.example.net", "app.example.com", "nothex.preview.example.net", "x" * 32],
    )
    def test_any_other_host_names_no_preview(self, host: str) -> None:
        assert origin.preview_id_from_host(host) is None

    def test_without_a_site_no_host_is_a_preview(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "SANDBOX_PREVIEW_BASE_URL", None)
        assert origin.preview_id_from_host(f"{uuid4().hex}.preview.example.net") is None
        with pytest.raises(ConfigurationError, match="not set up"):
            origin.preview_origin(uuid4())


@pytest.fixture
def sandboxd(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[Callable[[httpx.Request], httpx.Response]], list[httpx.Request]]:
    """Answer the control routes from a handler, and record what was asked."""

    def install(handler: Callable[[httpx.Request], httpx.Response]) -> list[httpx.Request]:
        seen: list[httpx.Request] = []
        real = httpx.AsyncClient

        def answer(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return handler(request)

        monkeypatch.setattr(
            remote.httpx,
            "AsyncClient",
            lambda **kwargs: real(transport=httpx.MockTransport(answer), **kwargs),
        )
        return seen

    return install


class TestSandboxd:
    async def test_registering_a_port_sends_the_connection_token(self, sandboxd) -> None:
        seen = sandboxd(lambda _: httpx.Response(201, json={"id": "r1", "state": "starting"}))
        registered = await remote.register(_connection(), session_id="s/1", port=5173)
        assert registered == RemotePreview(id="r1", state="starting")
        assert str(seen[0].url) == "http://sandboxd:8080/sessions/s%2F1/previews"
        assert seen[0].headers["X-Sandbox-Token"] == "sandbox-secret"
        assert json.loads(seen[0].content) == {"port": 5173}

    @pytest.mark.parametrize("status", [404, 405])
    async def test_a_service_without_previews_says_so(self, sandboxd, status: int) -> None:
        sandboxd(lambda _: httpx.Response(status))
        with pytest.raises(PreviewsUnsupportedError, match="cannot show live previews yet"):
            await remote.register(_connection(), session_id="s", port=5173)

    @pytest.mark.parametrize(
        ("response", "message"),
        [
            (
                httpx.Response(409, json={"detail": "Port 22 is not allowed"}),
                "Port 22 is not allowed",
            ),
            (httpx.Response(403, text="no"), "refused to preview this port"),
            (httpx.Response(422, json=["not", "a", "dict"]), "refused to preview this port"),
        ],
    )
    async def test_a_refused_port_carries_its_reason(
        self, sandboxd, response: httpx.Response, message: str
    ) -> None:
        sandboxd(lambda _: response)
        with pytest.raises(PreviewsUnsupportedError, match=message):
            await remote.register(_connection(), session_id="s", port=22)

    async def test_a_long_reason_is_kept_to_what_the_row_holds(self, sandboxd) -> None:
        reason = "Build failed\n" + "x" * 2000
        sandboxd(
            lambda _: httpx.Response(200, json={"id": "r1", "state": "error", "reason": reason})
        )
        answered = await remote.register(_connection(), session_id="s", port=5173)
        assert answered.reason is not None and len(answered.reason) == 1000
        assert answered.reason.startswith("Build failed\n") and answered.reason.endswith("…")

    async def test_a_refused_credential_is_named(self, sandboxd) -> None:
        sandboxd(lambda _: httpx.Response(401))
        with pytest.raises(BadRequestError, match="refused this connection's credential"):
            await remote.register(_connection(), session_id="s", port=5173)

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(500),
            httpx.Response(200, json={"id": "r1", "state": "asleep"}),
            httpx.Response(200, json={"id": "r" * 129, "state": "ready"}),
            httpx.Response(200, json={"id": "", "state": "ready"}),
        ],
        ids=["error", "unknown-state", "long-id", "empty-id"],
    )
    async def test_other_answers_are_the_service_failing(
        self, sandboxd, response: httpx.Response
    ) -> None:
        sandboxd(lambda _: response)
        with pytest.raises(ExternalServiceError):
            await remote.register(_connection(), session_id="s", port=5173)

    async def test_capabilities_say_which_ports_are_served(self, sandboxd) -> None:
        seen = sandboxd(
            lambda _: httpx.Response(
                200,
                json={
                    "supported": True,
                    "reason": None,
                    "allowed_ports": [5173, 3000],
                    "limits": {"connections": 16},
                },
            )
        )
        answered = await remote.capabilities(_connection(), session_id="s/1")
        assert answered == RemoteCapabilities(supported=True, allowed_ports=(5173, 3000))
        assert str(seen[0].url) == "http://sandboxd:8080/sessions/s%2F1/previews/capabilities"
        assert seen[0].headers["X-Sandbox-Token"] == "sandbox-secret"

    @pytest.mark.parametrize(
        "response",
        [httpx.Response(404), httpx.Response(200, json={"allowed_ports": "all"})],
        ids=["older-service", "unreadable"],
    )
    async def test_capabilities_nobody_can_read_are_none(
        self, sandboxd, response: httpx.Response
    ) -> None:
        sandboxd(lambda _: response)
        assert await remote.capabilities(_connection(), session_id="s") is None

    async def test_an_unreachable_service_is_named(self, sandboxd) -> None:
        def refuse(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        sandboxd(refuse)
        with pytest.raises(ExternalServiceError, match="did not answer"):
            await remote.inspect(_connection(), session_id="s", remote_id="r1")

    async def test_inspecting_reads_the_state_or_nothing_once_gone(self, sandboxd) -> None:
        answers = iter(
            [
                httpx.Response(200, json={"id": "r1", "state": "ready", "extra": 1}),
                httpx.Response(404),
                httpx.Response(502),
            ]
        )
        sandboxd(lambda _: next(answers))
        connection = _connection()
        assert (await remote.inspect(connection, session_id="s", remote_id="r1")) == (
            RemotePreview(id="r1", state="ready")
        )
        assert await remote.inspect(connection, session_id="s", remote_id="r1") is None
        with pytest.raises(ExternalServiceError):
            await remote.inspect(connection, session_id="s", remote_id="r1")

    async def test_closing_a_gone_preview_is_closed(self, sandboxd) -> None:
        answers = iter([httpx.Response(204), httpx.Response(404), httpx.Response(500)])
        seen = sandboxd(lambda _: next(answers))
        connection = _connection()
        await remote.close(connection, session_id="s", remote_id="r 1")
        await remote.close(connection, session_id="s", remote_id="r1")
        assert seen[0].method == "DELETE" and str(seen[0].url).endswith("/previews/r%201")
        with pytest.raises(ExternalServiceError):
            await remote.close(connection, session_id="s", remote_id="r1")


class TestUpstream:
    @pytest.mark.parametrize(
        ("base", "http", "ws"),
        [
            ("https://sandboxd.example/", "https://sandboxd.example", "wss://sandboxd.example"),
            ("http://sandboxd:8080", "http://sandboxd:8080", "ws://sandboxd:8080"),
        ],
    )
    def test_relay_addresses_keep_the_path_and_query(self, base: str, http: str, ws: str) -> None:
        upstream = PreviewUpstream.of(
            _connection(base_url=base), session_id="sess", remote_id="reg"
        )
        prefix = "/sessions/sess/previews/reg"
        assert upstream.http_url("/src/main.ts", "t=1") == f"{http}{prefix}/http/src/main.ts?t=1"
        assert upstream.ws_url("/", "") == f"{ws}{prefix}/ws/"
        assert upstream.headers == {"X-Sandbox-Token": "sandbox-secret"}
        assert "sandbox-secret" not in repr(upstream)

    async def test_the_relay_client_is_shared_until_closed(self) -> None:
        first = remote.relay_client()
        assert remote.relay_client() is first
        await first.aclose()
        second = remote.relay_client()
        assert second is not first
        await second.aclose()

    async def test_shutdown_closes_the_relay_client(self, monkeypatch) -> None:
        client = remote.relay_client()
        await remote.close_relay_client()
        assert client.is_closed and remote._relay_client is None
        await remote.close_relay_client()  # nothing open: nothing to do
        # A client whose loop has gone cannot be closed, only dropped.
        stale = remote.relay_client()
        monkeypatch.setattr(stale, "aclose", AsyncMock(side_effect=RuntimeError("loop closed")))
        await remote.close_relay_client()
        assert remote._relay_client is None and remote._relay_loop is None

    async def test_the_relay_client_keeps_no_cookies(self) -> None:
        # One client serves every tenant's preview; a kept cookie would reach the next.
        client = remote.relay_client()
        request = httpx.Request("GET", "http://sandboxd:8080/sessions/s/previews/r/http/")
        client.cookies.extract_cookies(
            httpx.Response(200, headers={"set-cookie": "sid=tenant-a; Path=/"}, request=request)
        )
        assert len(client.cookies.jar) == 0
        await client.aclose()


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The service's collaborators, each a mock the test can set."""
    connections = MagicMock()
    connections.resolve = AsyncMock(return_value=_connection())
    connections.resolve_for_teardown = AsyncMock(return_value=_connection())
    conversations = MagicMock()
    conversations.get_conversation = AsyncMock()
    sessions = MagicMock()
    sessions.verify_access_session = AsyncMock()
    state = SimpleNamespace(
        connections=connections,
        conversations=conversations,
        sessions=sessions,
        workspace=AsyncMock(),
        record_live=AsyncMock(return_value=True),
        get=AsyncMock(),
        open_for_workspace=AsyncMock(return_value=[]),
        list_for_conversation=AsyncMock(return_value=[]),
        create=AsyncMock(),
        set_state=AsyncMock(side_effect=lambda _db, row, **changes: _apply(row, changes)),
        register=AsyncMock(return_value=RemotePreview(id="reg-1", state="starting")),
        inspect=AsyncMock(return_value=RemotePreview(id="reg-1", state="ready")),
        close=AsyncMock(),
        actor=AsyncMock(side_effect=lambda _db, org, user: _ctx_for(org, user)),
        mfa_required=AsyncMock(return_value=False),
        org_session=AsyncMock(),
    )
    monkeypatch.setattr(service, "SandboxConnectionService", lambda _db: connections)
    monkeypatch.setattr(service, "ConversationService", lambda _db: conversations)
    monkeypatch.setattr(service, "SessionService", lambda _db: sessions)
    monkeypatch.setattr(service.agent_workspace_repo, "get", state.workspace)
    monkeypatch.setattr(service.agent_workspace_repo, "record_live_session", state.record_live)
    for name in ("get", "open_for_workspace", "list_for_conversation", "create", "set_state"):
        monkeypatch.setattr(service.preview_repo, name, getattr(state, name))
    for name in ("register", "inspect", "close"):
        monkeypatch.setattr(service.remote, name, getattr(state, name))
    monkeypatch.setattr(service, "current_actor", state.actor)
    monkeypatch.setattr(service, "deployment_requires_mfa", state.mfa_required)
    monkeypatch.setattr(service, "require_organization_session", state.org_session)
    return state


def _apply(row: Any, changes: dict[str, Any]) -> Any:
    for key, value in changes.items():
        if value is not None or key != "closed_at":
            setattr(row, key, value)
    return row


def _ctx_for(organization_id: UUID, user_id: UUID) -> AuthContext:
    return AuthContext(user_id=user_id, organization_id=organization_id, role="member")


class TestEffectiveState:
    def test_closed_and_expired_win_over_what_sandboxd_said(self) -> None:
        now = datetime.now(UTC)
        assert effective_state(_row(closed_at=now, reason="Closed."), now) == ("closed", "Closed.")
        state, reason = effective_state(_row(expires_at=now), now)
        assert state == "expired" and reason is not None and "ran out" in reason
        assert effective_state(_row(state="starting"), now) == ("starting", None)


class TestPrepare:
    async def test_the_open_preview_is_left_to_the_registration_that_replaces_it(
        self, world
    ) -> None:
        """Opus review: closing it here closed a working preview for a port sandboxd
        then refused. sandboxd replaces it only once the new one registers."""
        ctx = _ctx()
        conversation_id = uuid4()
        workspace = _workspace(conversation_id)
        world.workspace.return_value = workspace
        world.open_for_workspace.return_value = [_row()]

        target = await SandboxPreviewService(MagicMock()).prepare(
            ctx,
            conversation_id=conversation_id,
            agent_workspace_id=workspace.id,
            live_session_id="sess-1",
        )

        assert target.session_id == "sess-1" and target.agent_workspace_id == workspace.id
        world.record_live.assert_not_awaited()
        world.connections.resolve.assert_awaited_once_with(
            ctx, workspace.connection_id, ensure_default=False
        )
        world.close.assert_not_awaited()
        world.set_state.assert_not_awaited()

    @pytest.mark.parametrize(
        "changes",
        [
            {"scope": "user"},
            {"backend": "state"},
            {"project_id": uuid4()},
            {"conversation_id": uuid4()},
            {"connection_id": None},
        ],
    )
    async def test_anything_but_the_conversation_container_is_refused(
        self, world, changes: dict[str, Any]
    ) -> None:
        conversation_id = uuid4()
        world.workspace.return_value = _workspace(**{"conversation_id": conversation_id, **changes})
        with pytest.raises(BadRequestError, match="this run has none"):
            await SandboxPreviewService(MagicMock()).prepare(
                _ctx(),
                conversation_id=conversation_id,
                agent_workspace_id=uuid4(),
                live_session_id=None,
            )

    async def test_a_container_not_started_is_named(self, world) -> None:
        conversation_id = uuid4()
        world.workspace.return_value = _workspace(conversation_id, session_id=None)
        with pytest.raises(BadRequestError, match="Start the server with execute"):
            await SandboxPreviewService(MagicMock()).prepare(
                _ctx(),
                conversation_id=conversation_id,
                agent_workspace_id=uuid4(),
                live_session_id=None,
            )

    async def test_the_session_a_run_started_is_written_to_the_row(self, world) -> None:
        ctx = _ctx()
        conversation_id = uuid4()
        workspace = _workspace(conversation_id, session_id=None)
        world.workspace.return_value = workspace

        target = await SandboxPreviewService(MagicMock()).prepare(
            ctx,
            conversation_id=conversation_id,
            agent_workspace_id=workspace.id,
            live_session_id="sess-live",
        )

        assert target.session_id == "sess-live"
        published = world.record_live.await_args.kwargs
        assert published["workspace_id"] == workspace.id
        assert published["initial_session_id"] is None
        assert published["session_id"] == "sess-live"
        assert published["scope_key"] == "conversation-scope"

    async def test_a_row_that_moved_to_another_session_is_retried(self, world) -> None:
        conversation_id = uuid4()
        world.workspace.return_value = _workspace(conversation_id, session_id="sess-old")
        world.record_live.return_value = False
        with pytest.raises(ConflictError, match="Call open_preview again"):
            await SandboxPreviewService(MagicMock()).prepare(
                _ctx(),
                conversation_id=conversation_id,
                agent_workspace_id=uuid4(),
                live_session_id="sess-live",
            )

    async def test_a_cloud_sandbox_cannot_preview_yet(self, world) -> None:
        conversation_id = uuid4()
        world.workspace.return_value = _workspace(conversation_id)
        world.connections.resolve.return_value = _connection(kind="daytona")
        with pytest.raises(PreviewsUnsupportedError, match="runs on daytona"):
            await SandboxPreviewService(MagicMock()).prepare(
                _ctx(),
                conversation_id=conversation_id,
                agent_workspace_id=uuid4(),
                live_session_id=None,
            )


class TestSettle:
    def _target(self) -> PreviewTarget:
        return PreviewTarget(connection=_connection(), agent_workspace_id=uuid4(), session_id="s")

    async def test_a_starting_server_is_waited_for(self, world, monkeypatch) -> None:
        monkeypatch.setattr(service, "_POLL_SECONDS", 0)
        world.inspect.side_effect = [
            RemotePreview(id="r", state="starting"),
            RemotePreview(id="r", state="ready"),
        ]
        settled = await settle(self._target(), RemotePreview(id="r", state="starting"))
        assert settled.state == "ready" and world.inspect.await_count == 2

    async def test_a_registration_that_vanished_is_stopped(self, world, monkeypatch) -> None:
        monkeypatch.setattr(service, "_POLL_SECONDS", 0)
        world.inspect.return_value = None
        settled = await settle(self._target(), RemotePreview(id="r", state="starting"))
        assert settled.state == "stopped"

    async def test_the_wait_is_bounded(self, world, monkeypatch) -> None:
        monkeypatch.setattr(service, "READY_WAIT_SECONDS", 0)
        settled = await settle(self._target(), RemotePreview(id="r", state="starting"))
        assert settled.state == "starting" and world.inspect.await_count == 0


class TestListAndRecord:
    async def test_previews_are_listed_for_whoever_may_take_a_turn(self, world) -> None:
        ctx = _ctx()
        conversation_id = uuid4()
        world.list_for_conversation.return_value = [_row(conversation_id=conversation_id)]
        world.workspace.return_value = _workspace(conversation_id)
        listed = await SandboxPreviewService(MagicMock()).list(ctx, conversation_id)
        assert listed.total == 1 and listed.items[0].state == "ready"
        world.conversations.get_conversation.assert_awaited_once_with(
            conversation_id,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            for_write=True,
            turn=True,
            include_favourite=False,
            ctx=ctx,
        )

    async def test_listing_asks_sandboxd_for_each_open_preview(self, world) -> None:
        # A server that answered after the tool stopped waiting would otherwise
        # show as starting until the preview was opened.
        conversation_id = uuid4()
        starting = _row(conversation_id=conversation_id, state="starting")
        closed = _row(conversation_id=conversation_id, closed_at=datetime.now(UTC), state="closed")
        world.list_for_conversation.return_value = [starting, closed]
        world.workspace.return_value = _workspace(conversation_id)
        listed = await SandboxPreviewService(MagicMock()).list(_ctx(), conversation_id)
        assert [item.state for item in listed.items] == ["ready", "closed"]
        world.inspect.assert_awaited_once()

    async def test_a_preview_sandboxd_has_forgotten_is_stopped(self, world) -> None:
        conversation_id = uuid4()
        world.list_for_conversation.return_value = [_row(conversation_id=conversation_id)]
        world.workspace.return_value = _workspace(conversation_id)
        world.inspect.return_value = None
        listed = await SandboxPreviewService(MagicMock()).list(_ctx(), conversation_id)
        assert listed.items[0].state == "stopped"
        assert listed.items[0].reason == "The sandbox ended the preview."

    @pytest.mark.parametrize("workspace", ["gone", "no session"])
    async def test_a_preview_whose_container_is_gone_is_stopped(
        self, world, workspace: str
    ) -> None:
        # Known gone, unlike sandboxd not answering: the list must not say ready
        # while entry refuses it.
        conversation_id = uuid4()
        world.list_for_conversation.return_value = [_row(conversation_id=conversation_id)]
        world.workspace.return_value = (
            None if workspace == "gone" else _workspace(conversation_id, session_id=None)
        )
        listed = await SandboxPreviewService(MagicMock()).list(_ctx(), conversation_id)
        assert listed.items[0].state == "stopped"
        assert "Ask the agent to start the app again" in (listed.items[0].reason or "")
        world.inspect.assert_not_awaited()

    async def test_a_preview_already_stopped_for_its_container_is_not_rewritten(
        self, world
    ) -> None:
        conversation_id = uuid4()
        world.list_for_conversation.return_value = [
            _row(conversation_id=conversation_id, state="stopped", reason=service._CONTAINER_GONE)
        ]
        world.workspace.return_value = None
        listed = await SandboxPreviewService(MagicMock()).list(_ctx(), conversation_id)
        assert listed.items[0].state == "stopped"
        world.set_state.assert_not_awaited()

    async def test_the_last_state_stands_when_sandboxd_cannot_be_asked(self, world) -> None:
        conversation_id = uuid4()
        world.list_for_conversation.return_value = [
            _row(conversation_id=conversation_id, state="starting")
        ]
        world.workspace.return_value = _workspace(conversation_id)
        world.connections.resolve.side_effect = BadRequestError(message="gone")
        listed = await SandboxPreviewService(MagicMock()).list(_ctx(), conversation_id)
        assert listed.items[0].state == "starting"
        world.set_state.assert_not_awaited()

    @pytest.mark.parametrize("action", ["list", "close"])
    async def test_an_impersonation_cannot_list_or_close(
        self, world, monkeypatch, action: str
    ) -> None:
        monkeypatch.setattr(service, "current_impersonation", object)
        previews = SandboxPreviewService(MagicMock())
        with pytest.raises(AuthorizationError, match="your own sign-in"):
            if action == "list":
                await previews.list(_ctx(), uuid4())
            else:
                await previews.close(_ctx(), uuid4(), uuid4())
        world.conversations.get_conversation.assert_not_awaited()

    @pytest.mark.parametrize(
        "changes",
        [
            {"user_id": None},
            {"api_key_id": uuid4()},
            {"key_scopes": frozenset({"agents:run"})},
            {"subject_is_publisher_fallback": True},
        ],
    )
    async def test_a_key_or_a_stand_in_is_not_a_person(self, world, changes) -> None:
        values = {"user_id": uuid4(), "organization_id": uuid4(), "role": "member", **changes}
        with pytest.raises(AuthorizationError, match="signed-in person"):
            await SandboxPreviewService(MagicMock()).list(AuthContext(**values), uuid4())

    async def test_a_registration_is_recorded_with_its_lifetime(self, world) -> None:
        ctx = _ctx()
        conversation_id = uuid4()
        world.create.side_effect = lambda _db, **values: _row(
            **{k: v for k, v in values.items() if k in _row().__dict__}
        )
        target = PreviewTarget(connection=_connection(), agent_workspace_id=uuid4(), session_id="s")
        read = await SandboxPreviewService(MagicMock()).record(
            ctx,
            target,
            RemotePreview(id="reg-9", state="ready"),
            conversation_id=conversation_id,
            created_by_id=ctx.user_id,
            port=3000,
            path="/app",
            title="Shop",
            ttl=timedelta(minutes=5),
        )
        assert read.port == 3000 and read.path == "/app" and read.state == "ready"
        values = world.create.await_args.kwargs
        assert values["remote_id"] == "reg-9"
        assert values["agent_workspace_id"] == target.agent_workspace_id
        assert values["expires_at"] - datetime.now(UTC) <= timedelta(minutes=5)

    async def test_recording_closes_the_row_of_the_registration_it_replaced(self, world) -> None:
        order: list[str] = []
        old = _row()
        world.open_for_workspace.return_value = [old]
        world.set_state.side_effect = lambda _db, row, **changes: (
            order.append("closed"),
            _apply(row, changes),
        )[1]
        world.create.side_effect = lambda _db, **values: order.append("created") or _row()
        target = PreviewTarget(connection=_connection(), agent_workspace_id=uuid4(), session_id="s")

        await SandboxPreviewService(MagicMock()).record(
            _ctx(),
            target,
            RemotePreview(id="reg-2", state="ready"),
            conversation_id=uuid4(),
            created_by_id=None,
            port=3000,
            path="/",
            title="Shop",
            ttl=timedelta(minutes=5),
        )

        # Closed first: one open preview per workspace is a unique index.
        assert order == ["closed", "created"]
        assert old.state == "closed" and old.reason == "The agent opened another preview."
        world.open_for_workspace.assert_awaited_once_with(ANY, target.agent_workspace_id)
        world.close.assert_not_awaited()


class TestEntry:
    async def test_an_impersonation_is_refused(self, world, monkeypatch) -> None:
        # The proxy accepts only an ordinary sign-in, so the address would not open.
        monkeypatch.setattr(service, "current_impersonation", object)
        row = _row()
        with pytest.raises(AuthorizationError, match="your own sign-in"):
            await SandboxPreviewService(MagicMock()).entry(
                _ctx(), row.conversation_id, row.id, session_id=uuid4(), mfa_verified=True
            )
        world.get.assert_not_awaited()

    async def test_a_running_preview_gets_a_one_minute_address(self, world) -> None:
        ctx = _ctx()
        row = _row()
        world.get.return_value = row
        world.workspace.return_value = _workspace(row.conversation_id)
        sign_in = uuid4()

        entry = await SandboxPreviewService(MagicMock()).entry(
            ctx, row.conversation_id, row.id, session_id=sign_in, mfa_verified=True
        )

        prefix = f"https://{row.id.hex}.preview.example.net/__agenticos/enter?token="
        assert entry.url.startswith(prefix)
        claim = read_sandbox_preview_token(entry.url.removeprefix(prefix), "entry")
        assert claim == SandboxPreviewClaim(
            preview_id=row.id,
            user_id=ctx.user_id,
            organization_id=ctx.organization_id,
            session_id=sign_in,
            mfa_verified=True,
        )
        assert entry.expires_at - datetime.now(UTC) <= timedelta(minutes=1)
        world.set_state.assert_not_awaited()

    async def test_a_server_that_changed_is_recorded_first(self, world) -> None:
        row = _row(state="starting")
        world.get.return_value = row
        world.workspace.return_value = _workspace(row.conversation_id)
        await SandboxPreviewService(MagicMock()).entry(
            _ctx(), row.conversation_id, row.id, session_id=None, mfa_verified=False
        )
        assert row.state == "ready"

    async def test_a_stopped_server_is_refused_with_its_reason(self, world) -> None:
        row = _row()
        world.get.return_value = row
        world.workspace.return_value = _workspace(row.conversation_id)
        world.inspect.return_value = None
        with pytest.raises(ConflictError, match="The sandbox ended the preview"):
            await SandboxPreviewService(MagicMock()).entry(
                _ctx(), row.conversation_id, row.id, session_id=None, mfa_verified=False
            )
        assert row.state == "stopped"

    async def test_a_closed_preview_is_refused_without_asking_sandboxd(self, world) -> None:
        row = _row(closed_at=datetime.now(UTC), reason=None)
        world.get.return_value = row
        with pytest.raises(ConflictError, match="not running"):
            await SandboxPreviewService(MagicMock()).entry(
                _ctx(), row.conversation_id, row.id, session_id=None, mfa_verified=False
            )
        world.inspect.assert_not_awaited()

    async def test_another_conversations_preview_is_missing(self, world) -> None:
        world.get.return_value = None
        with pytest.raises(NotFoundError, match="Preview not found"):
            await SandboxPreviewService(MagicMock()).entry(
                _ctx(), uuid4(), uuid4(), session_id=None, mfa_verified=False
            )


class TestClose:
    async def test_closing_reaches_sandboxd_and_the_row(self, world) -> None:
        row = _row()
        world.get.return_value = row
        world.workspace.return_value = _workspace(row.conversation_id)
        await SandboxPreviewService(MagicMock()).close(_ctx(), row.conversation_id, row.id)
        world.close.assert_awaited_once()
        assert row.state == "closed" and row.closed_at is not None

    async def test_a_closed_preview_stays_as_it_was(self, world) -> None:
        row = _row(closed_at=datetime.now(UTC), state="closed")
        world.get.return_value = row
        await SandboxPreviewService(MagicMock()).close(_ctx(), row.conversation_id, row.id)
        world.set_state.assert_not_awaited()

    async def test_the_row_closes_when_sandboxd_cannot_be_reached(self, world) -> None:
        row = _row()
        world.get.return_value = row
        world.workspace.return_value = _workspace(row.conversation_id)
        world.connections.resolve_for_teardown.side_effect = BadRequestError(message="gone")
        await SandboxPreviewService(MagicMock()).close(_ctx(), row.conversation_id, row.id)
        world.close.assert_not_awaited()
        assert row.state == "closed"

    async def test_the_row_closes_when_sandboxd_refuses_the_close(self, world) -> None:
        row = _row()
        world.get.return_value = row
        world.workspace.return_value = _workspace(row.conversation_id)
        world.close.side_effect = ExternalServiceError(message="sandboxd failed")
        await SandboxPreviewService(MagicMock()).close(_ctx(), row.conversation_id, row.id)
        world.close.assert_awaited_once()
        assert row.state == "closed"

    async def test_the_row_closes_without_a_workspace(self, world) -> None:
        row = _row()
        world.get.return_value = row
        world.workspace.return_value = None
        await SandboxPreviewService(MagicMock()).close(_ctx(), row.conversation_id, row.id)
        assert row.state == "closed"


class TestAuthorize:
    def _claim(self, row: Any, **changes: Any) -> SandboxPreviewClaim:
        values: dict[str, Any] = {
            "preview_id": row.id,
            "user_id": uuid4(),
            "organization_id": uuid4(),
            "session_id": uuid4(),
            "mfa_verified": True,
        }
        values.update(changes)
        return SandboxPreviewClaim(**values)

    async def test_every_link_is_rechecked(self, world) -> None:
        row = _row(path="/admin")
        world.get.return_value = row
        world.workspace.return_value = _workspace(row.conversation_id)
        claim = self._claim(row)

        authorized = await SandboxPreviewService(MagicMock()).authorize(claim)

        assert authorized.path == "/admin" and authorized.upstream.remote_id == "reg-1"
        world.actor.assert_awaited_once()
        world.org_session.assert_awaited_once()
        world.sessions.verify_access_session.assert_awaited_once_with(
            payload={"sid": str(claim.session_id)}, subject=str(claim.user_id)
        )
        world.conversations.get_conversation.assert_awaited_once()

    async def test_a_sign_in_without_its_second_factor_is_refused(self, world) -> None:
        world.mfa_required.return_value = True
        row = _row()
        with pytest.raises(AuthenticationError, match="Two-step"):
            await SandboxPreviewService(MagicMock()).authorize(self._claim(row, mfa_verified=False))

    async def test_a_sign_in_with_no_session_row_skips_that_check(self, world) -> None:
        row = _row()
        world.get.return_value = row
        world.workspace.return_value = _workspace(row.conversation_id)
        await SandboxPreviewService(MagicMock()).authorize(self._claim(row, session_id=None))
        world.sessions.verify_access_session.assert_not_awaited()

    async def test_a_gone_preview_is_missing(self, world) -> None:
        world.get.return_value = None
        with pytest.raises(NotFoundError):
            await SandboxPreviewService(MagicMock()).authorize(self._claim(_row()))

    async def test_an_expired_preview_is_refused(self, world) -> None:
        row = _row(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        world.get.return_value = row
        with pytest.raises(ConflictError, match="ran out"):
            await SandboxPreviewService(MagicMock()).authorize(self._claim(row))

    async def test_a_closed_preview_without_reason_is_refused(self, world) -> None:
        row = _row(closed_at=datetime.now(UTC), reason=None)
        world.get.return_value = row
        with pytest.raises(ConflictError, match="closed"):
            await SandboxPreviewService(MagicMock()).authorize(self._claim(row))


class _DriverViolation(Exception):
    """asyncpg's integrity error, which names the constraint it broke."""

    def __init__(self, constraint_name: str) -> None:
        super().__init__(constraint_name)
        self.constraint_name = constraint_name


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    previews = MagicMock()
    target = PreviewTarget(connection=_connection(), agent_workspace_id=uuid4(), session_id="s")
    previews.prepare = AsyncMock(return_value=target)
    previews.record = AsyncMock()
    state = SimpleNamespace(
        previews=previews,
        target=target,
        register=AsyncMock(return_value=RemotePreview(id="r", state="starting")),
        capabilities=AsyncMock(return_value=None),
        settle=AsyncMock(),
    )

    @asynccontextmanager
    async def session() -> AsyncIterator[MagicMock]:
        yield MagicMock()

    monkeypatch.setattr(run_port, "get_db_context", session)
    monkeypatch.setattr(run_port, "SandboxPreviewService", lambda _db: previews)
    monkeypatch.setattr(run_port.remote, "register", state.register)
    monkeypatch.setattr(run_port.remote, "capabilities", state.capabilities)
    monkeypatch.setattr(run_port, "settle", state.settle)
    return state


def _port(
    session_id: str | None = None, execution: run_port.ExecutionTarget | None = None
) -> run_port.RunSandboxPreview:
    ref = None if session_id is None else SimpleNamespace(id=session_id)
    return run_port.RunSandboxPreview(
        _ctx(),
        conversation_id=uuid4(),
        agent_workspace_id=uuid4(),
        workspace=cast(Workspace, SimpleNamespace(ref=ref)),
        created_by_id=uuid4(),
        execution=execution,
    )


def _read(**changes: Any) -> Any:
    return service.to_read(_row(**changes), datetime.now(UTC))


class TestRunPort:
    @pytest.mark.parametrize(
        ("path", "cleaned"),
        [
            ("", "/"),
            ("  dashboard ", "/dashboard"),
            ("/a?b=1#c", "/a?b=1#c"),
            ("/a%20b?q=x%26y", "/a%20b?q=x%26y"),
            ("/文档", "/%E6%96%87%E6%A1%A3"),
            ("//evil.example", None),
            ("/\\evil.example", None),
            ("/a b", None),
            ("/a\x00", None),
            ("/" + "a" * 2048, None),
            # Stored encoded: 341 `ą` fill 2,047 characters, 342 would be 2,053.
            ("/" + "ą" * 341, "/" + "%C4%85" * 341),
            ("/" + "ą" * 342, None),
        ],
    )
    def test_a_path_stays_on_the_preview(self, path: str, cleaned: str | None) -> None:
        assert run_port.clean_path(path) == cleaned

    @pytest.mark.parametrize(
        ("state", "reason", "said"),
        [
            ("ready", None, "open it with Open on the preview card"),
            ("starting", None, "Nothing answered on port 5173"),
            ("error", "Port 5173 refused the connection.", "Port 5173 refused the connection."),
            ("stopped", None, "The server is not running."),
        ],
    )
    async def test_the_agent_is_told_the_state_and_what_next(
        self, run, state: str, reason: str | None, said: str
    ) -> None:
        run.settle.return_value = RemotePreview(id="r", state="ready")
        run.previews.record.return_value = _read(state=state, reason=reason)

        answer = json.loads(await _port().open_preview(5173, path="app", title="  "))

        assert said in answer["message"]
        assert set(answer["sandbox_preview"]) == {"id", "title", "state", "reason", "port", "path"}
        assert answer["sandbox_preview"]["state"] == state
        recorded = run.previews.record.await_args.kwargs
        assert recorded["path"] == "/app" and recorded["title"] == "App on port 5173"

    @pytest.mark.parametrize(
        ("port", "path", "said"),
        [(0, "/", "between 1 and 65535"), (70000, "/", "between 1 and 65535"), (80, "//x", "path")],
    )
    async def test_bad_arguments_are_refused_before_anything_opens(
        self, run, port: int, path: str, said: str
    ) -> None:
        assert said in await _port().open_preview(port, path=path, title=None)
        run.previews.prepare.assert_not_awaited()

    @pytest.mark.parametrize(
        ("capabilities", "said"),
        [
            (
                RemoteCapabilities(supported=True, allowed_ports=(8000, 3000)),
                "previews only ports 3000, 8000",
            ),
            (RemoteCapabilities(supported=True), "previews no ports"),
            (RemoteCapabilities(supported=False, reason="Runtime has no previews."), "no previews"),
            (RemoteCapabilities(supported=False), "cannot show previews of this sandbox"),
        ],
    )
    async def test_a_port_sandboxd_would_refuse_leaves_the_open_preview_alone(
        self, run, capabilities: RemoteCapabilities, said: str
    ) -> None:
        """Opus review: a refused port used to close the working preview first."""
        run.capabilities.return_value = capabilities

        assert said in await _port().open_preview(5173, path="/", title=None)

        run.register.assert_not_awaited()
        run.previews.record.assert_not_awaited()

    async def test_an_allowed_port_is_registered(self, run) -> None:
        run.capabilities.return_value = RemoteCapabilities(supported=True, allowed_ports=(5173,))
        run.settle.return_value = RemotePreview(id="r", state="ready")
        run.previews.record.return_value = _read()

        await _port().open_preview(5173, path="/", title=None)

        run.register.assert_awaited_once()
        assert run.capabilities.await_args.kwargs == {"session_id": "s"}

    async def test_the_run_hands_over_the_session_it_holds(self, run) -> None:
        run.settle.return_value = RemotePreview(id="r", state="ready")
        run.previews.record.return_value = _read()
        await _port("sess-live").open_preview(5173, path="/", title=None)
        assert run.previews.prepare.await_args.kwargs["live_session_id"] == "sess-live"
        await _port().open_preview(5173, path="/", title=None)
        assert run.previews.prepare.await_args.kwargs["live_session_id"] is None

    async def test_a_refusal_reaches_the_agent_as_a_sentence(self, run) -> None:
        run.register.side_effect = PreviewsUnsupportedError(message="Not on this service.")
        assert await _port().open_preview(5173, path="/", title=None) == "Not on this service."

    async def test_project_execution_is_refused(self, run) -> None:
        # The server would be running in the project's container, which this
        # conversation's preview cannot reach.
        project = SimpleNamespace(execution_target="project")
        answer = await _port(execution=project).open_preview(5173, path="/", title=None)
        assert "Choose agent execution" in answer
        run.previews.prepare.assert_not_awaited()
        run.previews.record.return_value = _read()
        run.settle.return_value = RemotePreview(id="r", state="ready")
        agent = SimpleNamespace(execution_target="agent")
        assert "sandbox_preview" in await _port(execution=agent).open_preview(
            5173, path="/", title=None
        )

    async def test_parallel_calls_open_one_at_a_time(self, run) -> None:
        # sandboxd keeps one registration per session; overlapping calls would
        # replace each other's registration between prepare and record.
        inside = 0
        overlapped = False

        async def register(*_args: Any, **_kwargs: Any) -> RemotePreview:
            nonlocal inside, overlapped
            inside += 1
            overlapped = overlapped or inside > 1
            await anyio.sleep(0.01)
            inside -= 1
            return RemotePreview(id="r", state="ready")

        run.register.side_effect = register
        run.settle.return_value = RemotePreview(id="r", state="ready")
        run.previews.record.return_value = _read()
        port = _port()
        async with anyio.create_task_group() as group:
            group.start_soon(lambda: port.open_preview(5173, path="/", title=None))
            group.start_soon(lambda: port.open_preview(3000, path="/", title=None))
        assert run.register.await_count == 2 and not overlapped

    @pytest.mark.parametrize("fails", ["settle", "record"])
    async def test_a_registration_no_row_names_is_closed(
        self, run, monkeypatch, fails: str
    ) -> None:
        close = AsyncMock()
        monkeypatch.setattr(run_port.remote, "close", close)
        run.settle.return_value = RemotePreview(id="r", state="ready")
        if fails == "settle":
            run.settle.side_effect = BadRequestError(message="The sandbox went away.")
        else:
            run.previews.record.side_effect = BadRequestError(message="The sandbox went away.")
        assert await _port().open_preview(5173, path="/", title=None) == "The sandbox went away."
        close.assert_awaited_once_with(run.target.connection, session_id="s", remote_id="r")

    async def test_a_failed_close_is_logged_and_the_first_error_stands(
        self, run, monkeypatch, caplog
    ) -> None:
        monkeypatch.setattr(
            run_port.remote, "close", AsyncMock(side_effect=BadRequestError(message="down"))
        )
        run.settle.side_effect = BadRequestError(message="The sandbox went away.")
        assert await _port().open_preview(5173, path="/", title=None) == "The sandbox went away."
        assert "registration r left open: down" in caplog.text

    async def test_a_cancelled_run_still_closes_its_registration(self, run, monkeypatch) -> None:
        # Cancelled at the readiness barrier, before any row names the registration.
        closed: list[str] = []

        async def close(*_args: Any, remote_id: str, **_kwargs: Any) -> None:
            await anyio.lowlevel.checkpoint()  # only a shielded close gets past it
            closed.append(remote_id)

        monkeypatch.setattr(run_port.remote, "close", close)
        settling = anyio.Event()

        async def settle(*_args: Any) -> RemotePreview:
            settling.set()
            await anyio.sleep_forever()
            raise AssertionError("not reached")

        run.settle.side_effect = settle
        answered: list[str] = []

        async def call() -> None:
            answered.append(await _port().open_preview(5173, path="/", title=None))

        async with anyio.create_task_group() as group:
            group.start_soon(call)
            await settling.wait()
            group.cancel_scope.cancel()

        assert closed == ["r"]
        assert answered == []  # the cancellation went on, it was not turned into an answer
        run.previews.record.assert_not_awaited()

    async def test_a_close_that_hangs_gives_up_in_time(self, run, monkeypatch, caplog) -> None:
        async def close(*_args: Any, **_kwargs: Any) -> None:
            await anyio.sleep_forever()

        monkeypatch.setattr(run_port.remote, "close", close)
        monkeypatch.setattr(run_port, "_FORGET_SECONDS", 0.01)
        run.settle.side_effect = BadRequestError(message="The sandbox went away.")
        assert await _port().open_preview(5173, path="/", title=None) == "The sandbox went away."
        assert "registration r left open: close timed out" in caplog.text

    @staticmethod
    def _violation(constraint: str, *, wrapped: bool = False) -> IntegrityError:
        # asyncpg's error names the constraint; SQLAlchemy's adapter wraps it.
        driver = _DriverViolation(constraint)
        if not wrapped:
            return IntegrityError("insert", {}, driver)
        adapted = Exception("adapted")
        adapted.__cause__ = driver
        return IntegrityError("insert", {}, adapted)

    @pytest.mark.parametrize("wrapped", [False, True], ids=["driver", "adapted"])
    async def test_a_concurrent_open_is_retried_by_the_agent(self, run, wrapped: bool) -> None:
        run.settle.return_value = RemotePreview(id="r", state="ready")
        run.previews.record.side_effect = self._violation(
            "uq_sandbox_preview_open_workspace", wrapped=wrapped
        )
        assert "Call open_preview again" in await _port().open_preview(5173, path="/", title=None)

    async def test_any_other_integrity_error_is_a_defect(self, run, monkeypatch) -> None:
        close = AsyncMock()
        monkeypatch.setattr(run_port.remote, "close", close)
        run.settle.return_value = RemotePreview(id="r", state="ready")
        run.previews.record.side_effect = self._violation("fk_sandbox_previews_conversation")
        with pytest.raises(IntegrityError):
            await _port().open_preview(5173, path="/", title=None)
        # Nothing records the registration, so it is still closed.
        close.assert_awaited_once()


class TestTheTool:
    async def _call(self, toolset: Any, **args: Any) -> str:
        tool = toolset.tools["open_preview"]
        return await tool.function(**args)

    async def test_without_a_port_the_tool_says_where_previews_work(self) -> None:
        answer = await self._call(preview_tools(None), port=5173)
        assert "only in web chat" in answer

    async def test_with_a_port_the_call_is_handed_on(self) -> None:
        port = MagicMock()
        port.open_preview = AsyncMock(return_value="{}")
        assert await self._call(preview_tools(port), port=3000, path="/x", title="T") == "{}"
        port.open_preview.assert_awaited_once_with(3000, path="/x", title="T")

    async def test_the_tool_is_offered_only_when_the_binding_turns_it_on(self) -> None:
        def names(capability: Any) -> set[str]:
            return {
                name
                for child in capability.capabilities
                if (toolset := getattr(child, "toolset", None)) is not None
                for name in getattr(toolset, "tools", {})
            }

        assert "open_preview" not in names(build_workspace(include_execute=True))
        assert "open_preview" in names(build_workspace(include_execute=True, previews=True))

    def test_the_resource_key_is_exported(self) -> None:
        assert SANDBOX_PREVIEW_RESOURCE == "sandbox_preview"


class TestPublish:
    def _spec(self, backend: str) -> AgentSpec:
        return AgentSpec(
            name="Builder",
            capabilities=[
                CapabilityBindingSpec(
                    id="sandbox", config={"backend": backend, "dev_server_preview": True}
                )
            ],
        )

    async def test_previews_need_the_service_backend(self) -> None:
        problems = await agent_registry._sandbox_problems(
            MagicMock(), MagicMock(), self._spec("state")
        )
        assert any("Switch the backend to a sandbox connection" in p for p in problems)

    async def test_previews_need_a_preview_site(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "SANDBOX_PREVIEW_BASE_URL", None)
        problems = await agent_registry._sandbox_problems(
            MagicMock(), MagicMock(), self._spec("state")
        )
        assert any("SANDBOX_PREVIEW_BASE_URL" in p for p in problems)

    def test_previews_are_off_unless_turned_on(self) -> None:
        assert SandboxConfig().dev_server_preview is False
