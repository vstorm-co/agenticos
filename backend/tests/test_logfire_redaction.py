"""A request span must not carry a secret from the path out of the deployment.

With `LOGFIRE_TOKEN` set, every request becomes a span sent to Logfire, and the
ASGI instrumentation records the path and the full URL on it - keys Logfire's own
scrubber deliberately leaves alone. Logfire also attaches the endpoint's parsed
arguments. So a signed view token, a public link's key or a form's token left in
three places: the URL attributes, the arguments, and - when no route matched in
full - the span name.

And it left before the request ended: Logfire copies every span the moment it
starts into a pending span, which the console exporter prints to stdout and the
OTLP exporter can send on its own. So Logfire is configured here by
`setup_logfire` itself, console included, and the pending spans are read too.
The app is instrumented exactly as `create_app` instruments the real one.
"""

import base64
import contextlib
import json
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx2
import logfire
import pytest
from fastapi import APIRouter, FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from logfire.testing import TestExporter
from opentelemetry import baggage, propagate
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from pydantic_ai import Agent, BinaryContent
from pydantic_ai.models.test import TestModel

from app.agents.observability import suppress_content
from app.core.logfire_setup import instrument_app, setup_logfire, tracing_person
from app.core.security import create_artifact_view_token
from app.schemas.mfa import MfaVerify

pytestmark = pytest.mark.anyio


def test_personal_mcp_fields_and_validation_inputs_are_redacted():
    from app.core.logfire_setup import redact_secret_arguments
    from app.schemas.mcp_connection import McpConnectionUpdate

    request = Request(
        {"type": "http", "path": "/api/v1/me/mcp-connections", "query_string": b"", "headers": []}
    )
    values = McpConnectionUpdate.model_validate(
        {"auth_fields": {"KEY": "private-value"}, "auth_token": "private-value"}
    )
    attributes = {
        "values": {"data": values},
        "errors": [
            {"loc": ("body", "auth_fields", "KEY"), "input": "private-value"},
            {"loc": ("body", "url"), "input": {"auth_fields": {"KEY": "private-value"}}},
        ],
    }
    assert "private-value" not in repr(redact_secret_arguments(request, attributes))


@dataclass
class Captured:
    exporter: TestExporter
    capsys: pytest.CaptureFixture[str]

    def exported(self) -> str:
        """Every span the exporters were handed, the pending copies included."""
        return json.dumps(self.exporter.exported_spans_as_dict(_include_pending_spans=True))

    def console(self) -> str:
        """What the console exporter printed."""
        return self.capsys.readouterr().out


@pytest.fixture
def configured(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Iterator[Captured]:
    """Logfire as `setup_logfire` configures it, plus an exporter to read.

    The exporter is appended after the processors `setup_logfire` passes, as a
    deployment's exporters come after them; nothing is sent anywhere, and the
    console writes to the stdout `capsys` captures.
    """
    exporter = TestExporter()
    configure = logfire.configure

    def with_exporter(**kwargs: Any) -> Any:
        processors = [*kwargs.pop("additional_span_processors"), SimpleSpanProcessor(exporter)]
        kwargs["send_to_logfire"] = False
        return configure(**kwargs, additional_span_processors=processors)

    monkeypatch.setattr(logfire, "configure", with_exporter)
    monkeypatch.setattr("app.core.logfire_setup.settings.LOGFIRE_CONSOLE", True)
    setup_logfire()
    capsys.readouterr()
    try:
        yield Captured(exporter=exporter, capsys=capsys)
    finally:
        # The console stays on otherwise, and prints every later test's spans.
        configure(send_to_logfire=False, console=False)


async def test_run_identity_is_local_to_the_person_and_never_comes_from_headers(
    configured: Captured,
) -> None:
    agent = Agent(TestModel(), name="Support")
    logfire.instrument_pydantic_ai(agent)
    person = uuid4()
    headers: dict[str, str] = {}

    @agent.tool_plain
    def answer() -> str:
        propagate.inject(headers)
        return "ok"

    incoming = propagate.extract({"baggage": "user.id=external"})
    assert baggage.get_baggage("user.id", context=incoming) is None
    with tracing_person(person, include_content=True):
        await agent.run("Check")
        with tracing_person(None, include_content=True), logfire.span("anonymous"):
            pass
        with tracing_person(person, include_content=False), logfire.span("private"):
            pass
        with logfire.span("delegate"):
            pass
    with logfire.span("outside"):
        pass
    spans = {s.name: s.attributes or {} for s in configured.exporter.exported_spans}
    run = next(name for name in spans if name.startswith("invoke_agent"))
    assert spans[run]["gen_ai.agent.name"] == "Support"
    assert "baggage" not in headers
    for name in (
        run,
        "delegate",
        next(n for n in spans if "answer" in n),
        next(n for n in spans if n.startswith("chat")),
    ):
        assert spans[name]["user.id"] == str(person)
    for name in ("outside", "anonymous", "private"):
        assert "user.id" not in spans[name]


async def test_httpx_capture_all_redacts_mcp_member_assertions(
    configured: Captured, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.mcp_identity import IDENTITY_HEADER

    assertion = "signed.member.assertion"

    def server(request: httpx2.Request) -> httpx2.Response:
        assert request.headers[IDENTITY_HEADER] == assertion
        return httpx2.Response(200)

    monkeypatch.setenv("LOGFIRE_HTTPX_CAPTURE_ALL", "true")
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(server)) as client:
        logfire.instrument_httpx(client)
        await client.get(
            "https://mcp.example/mcp",
            headers={IDENTITY_HEADER: assertion, "X-Example": "captured-header"},
        )

    exported = configured.exported()
    assert "captured-header" in exported
    assert assertion not in exported
    assert assertion not in configured.console()


@pytest.mark.security
@pytest.mark.parametrize("header", ["X-AgenticOS-Member-Assertion", "X-Gateway-Person"])
async def test_httpx_capture_all_redacts_model_member_assertions(
    configured: Captured, monkeypatch: pytest.MonkeyPatch, header: str
) -> None:
    """A model profile names its own header, so the token is scrubbed by its value too."""
    from pydantic import SecretStr

    from app.agents.member_assertion import AssertedMember, MemberAssertionSigner

    signer = MemberAssertionSigner(
        header=header,
        issuer="agents",
        subject="user_id",
        lifetime_seconds=60,
        when_no_member="omit",
        key=SecretStr("k" * 32),
    )
    assertion = signer.sign(AssertedMember(user_id=uuid4(), organization_id=uuid4(), run_id=None))
    assert assertion is not None

    def server(request: httpx2.Request) -> httpx2.Response:
        assert request.headers[header] == assertion
        return httpx2.Response(200)

    monkeypatch.setenv("LOGFIRE_HTTPX_CAPTURE_ALL", "true")
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(server)) as client:
        logfire.instrument_httpx(client)
        await client.post(
            "https://gateway.example/v1/chat/completions",
            headers={header: assertion, "X-Example": "captured-header"},
        )

    exported = configured.exported()
    assert "captured-header" in exported
    # Logfire quotes what matched in its note: the JWS header segment, which only
    # names the algorithm. The claims and the signature never leave.
    _, claims, signature = assertion.split(".")
    for part in (claims, signature):
        assert part not in exported
        assert part not in configured.console()


@pytest.mark.security
@pytest.mark.parametrize("prefix", ["", "Bearer ", "Bearer%20", "token=%22", "\\n", '{"a": "'])
def test_the_assertion_value_pattern_finds_a_token_after_a_separator(prefix: str) -> None:
    import re

    from app.core.logfire_setup import SCRUBBING_PATTERNS

    def segment(part: bytes) -> str:
        return base64.urlsafe_b64encode(part).rstrip(b"=").decode()

    header = segment(json.dumps({"alg": "HS256"}).encode())
    token = ".".join((header, segment(json.dumps({"sub": "x"}).encode()), segment(b"sig")))
    found = re.compile("|".join(SCRUBBING_PATTERNS), re.IGNORECASE).search(prefix + token)
    assert found is not None
    assert found.group(0) == header


@pytest.mark.security
@pytest.mark.parametrize(
    "value",
    [
        "eyJ" * 100_000,
        "eyJ" + "a" * 300_000,
        "eyJa.eyJ" + "b" * 300_000,
        "%20eyJ" * 60_000,
        "\\neyJ" * 60_000,
    ],
)
def test_the_assertion_value_pattern_reads_a_long_value_once(value: str) -> None:
    """Logfire runs the patterns over every attribute value, some of them a caller's."""
    import re
    import time

    from app.core.logfire_setup import SCRUBBING_PATTERNS

    pattern = re.compile("|".join(SCRUBBING_PATTERNS), re.IGNORECASE)
    started = time.monotonic()
    assert pattern.search(value) is None
    # Linear: milliseconds. The backtracking pattern took minutes at this length,
    # so a generous bound still tells them apart on a loaded runner.
    assert time.monotonic() - started < 5.0


@pytest.mark.security
@pytest.mark.parametrize("setup_fails", [False, True])
async def test_protected_agent_traces_exclude_messages_files_and_tool_data(
    configured: Captured, setup_fails: bool
) -> None:
    model = TestModel(custom_output_text="sample-reply")
    agent = Agent(model, name="Support")
    logfire.instrument_pydantic_ai(agent, include_content=True)
    file_data = b"sample-file-content"

    @agent.tool_plain
    def lookup(order: str) -> str:
        assert order == "sample-argument"
        return "sample-result"

    with (
        patch.object(logfire, "instrument_pydantic_ai", side_effect=RuntimeError("unavailable"))
        if setup_fails
        else contextlib.nullcontext()
    ):
        suppress_content(agent)
    with patch.object(model, "gen_tool_args", return_value={"order": "sample-argument"}):
        result = await agent.run(
            ["sample-prompt", BinaryContent(data=file_data, media_type="image/png")]
        )

    assert result.output == "sample-reply"
    exported = configured.exported()
    assert "execute_tool lookup" in exported
    assert "gen_ai.usage.input_tokens" in exported
    for marker in ("sample-prompt", "sample-argument", "sample-result", "sample-reply"):
        assert marker not in exported
    assert base64.b64encode(file_data).decode() not in exported


def _instrumented_app() -> FastAPI:
    router = APIRouter()

    @router.get("/artifact-content/{token}")
    async def content(token: str) -> dict[str, int]:
        return {"length": len(token)}

    @router.get("/public/artifacts/{public_key}")
    async def public(public_key: str) -> dict[str, int]:
        return {"length": len(public_key)}

    @router.get("/public/workflow-forms/{token}")
    async def form(token: str) -> dict[str, int]:
        return {"length": len(token)}

    @router.get("/workflows/{workflow_id}/webhook-test/{token}")
    async def webhook_test(workflow_id: str, token: str) -> dict[str, int]:
        return {"length": len(workflow_id + token)}

    @router.post("/workflow-resume/{run_id}/{token}")
    async def resume(run_id: UUID, token: str) -> dict[str, int]:
        return {"length": len(token)}

    @router.post("/invitations/{token}/accept")
    async def accept(token: str) -> dict[str, int]:
        return {"length": len(token)}

    @router.delete("/invitations/{token}")
    async def revoke(token: str) -> dict[str, int]:
        return {"length": len(token)}

    @router.get("/artifacts/{artifact_id}")
    async def member(artifact_id: str) -> dict[str, str]:
        return {"id": artifact_id}

    # The widget socket's signature: both credentials arrive in the query.
    @router.websocket("/embed/{public_key}/ws")
    async def embed_socket(
        websocket: WebSocket,
        public_key: str,
        token: str | None = Query(default=None),
        visitor: str | None = Query(default=None, max_length=64),
    ) -> None:
        await websocket.accept()
        await websocket.send_text(str(len(public_key)))
        await websocket.close()

    # The provider's return: authlib reads `code` and `state` off the request, so
    # neither is an argument.
    @router.get("/oauth/{provider}/callback")
    async def callback(provider: str, request: Request) -> dict[str, int]:
        return {"length": len(request.query_params.get("code") or "")}

    @router.get("/oauth/{provider}/login")
    async def login(
        provider: str,
        invitation_handle: str | None = None,
        client: str | None = None,
        desktop_nonce: str | None = None,
    ) -> dict[str, str]:
        return {"provider": provider}

    @router.post("/auth/mfa/verify")
    async def verify_factor(body: MfaVerify) -> dict[str, bool]:
        return {"verified": bool(body.challenge)}

    @router.get("/agents")
    async def search(q: str = "", skip: int = 0, limit: int = 50) -> dict[str, str]:
        return {"q": q}

    app = FastAPI()
    # Through `include_router`, as the real API is: it is what makes a wrong-method
    # request name its span after the raw path (`app/core/otel_compat.py`).
    app.include_router(router, prefix="/api/v1")
    instrument_app(app)
    return app


async def _request(*requests: tuple[str, str]) -> None:
    async with AsyncClient(
        transport=ASGITransport(app=_instrumented_app()), base_url="http://test"
    ) as client:
        for method, path in requests:
            await client.request(method, path)


@pytest.mark.security
async def test_no_span_carries_a_secret_from_the_path(configured: Captured) -> None:
    token = create_artifact_view_token(
        uuid4(), expires_in=timedelta(minutes=5), nonce="n0", live=False, audience="public"
    )
    key, form_token = secrets.token_urlsafe(24), secrets.token_urlsafe(24)

    await _request(
        ("GET", f"/api/v1/artifact-content/{token}"),
        ("GET", f"/api/v1/public/artifacts/{key}?ref=mail"),
        ("POST", f"/api/v1/artifact-content/{token}"),
        ("GET", f"/api/v1/public/workflow-forms/{form_token}"),
    )

    exported = configured.exported()
    assert '"pending_span"' in exported, "the pending copies are part of what is read"
    for secret in (token, key, form_token):
        assert secret not in exported
    assert "/api/v1/artifact-content/[REDACTED]" in exported
    assert "/api/v1/public/artifacts/[REDACTED]?ref=mail" in exported
    assert "/api/v1/public/workflow-forms/[REDACTED]" in exported


@pytest.mark.security
async def test_the_console_does_not_print_a_secret_from_the_path(configured: Captured) -> None:
    """The console exporter is on by default and prints the pending span to stdout,
    where no logging filter runs."""
    token = create_artifact_view_token(
        uuid4(), expires_in=timedelta(minutes=5), nonce="n0", live=False, audience="public"
    )

    await _request(("GET", f"/api/v1/artifact-content/{token}"))

    printed = configured.console()
    assert token not in printed
    assert "GET /api/v1/artifact-content/[REDACTED]" in printed


@pytest.mark.security
async def test_a_path_parameter_that_is_not_the_secret_keeps_its_value(
    configured: Captured,
) -> None:
    """The workflow's id before `/webhook-test/<token>` names the workflow; only the
    token is the credential, in the path and in the arguments."""
    workflow_id, token = str(uuid4()), secrets.token_urlsafe(32)

    await _request(("GET", f"/api/v1/workflows/{workflow_id}/webhook-test/{token}"))

    exported = configured.exported()
    assert token not in exported
    assert f"/api/v1/workflows/{workflow_id}/webhook-test/[REDACTED]" in exported
    assert _arguments(configured) == [{"workflow_id": workflow_id, "token": "[REDACTED]"}]


def _arguments(configured: Captured) -> list[dict[str, str]]:
    """The endpoint arguments Logfire attached to each finished request span."""
    return [
        json.loads(span["attributes"]["fastapi.arguments.values"])
        for span in configured.exporter.exported_spans_as_dict()
        if "fastapi.arguments.values" in span["attributes"]
    ]


@pytest.mark.security
async def test_a_resume_link_keeps_its_run_and_loses_its_token(configured: Captured) -> None:
    """The resume token is the HMAC that wakes the run's Wait steps; the run id
    before it is not a credential and names the run being resumed."""
    run_id, token = str(uuid4()), secrets.token_hex(32)

    await _request(("POST", f"/api/v1/workflow-resume/{run_id}/{token}"))

    exported = configured.exported()
    assert token not in exported
    assert f"/api/v1/workflow-resume/{run_id}/[REDACTED]" in exported
    assert _arguments(configured) == [{"run_id": run_id, "token": "[REDACTED]"}]


@pytest.mark.security
async def test_no_span_carries_an_invitation_token(configured: Captured) -> None:
    """The invitee's accept and revoke routes take the token in the path."""
    token = secrets.token_urlsafe(32)

    await _request(
        ("POST", f"/api/v1/invitations/{token}/accept"),
        ("DELETE", f"/api/v1/invitations/{token}"),
    )

    exported = configured.exported()
    assert token not in exported
    assert "/api/v1/invitations/[REDACTED]/accept" in exported
    assert _arguments(configured) == [{"token": "[REDACTED]"}, {"token": "[REDACTED]"}]


async def test_a_route_with_nothing_secret_in_its_path_keeps_its_arguments(
    configured: Captured,
) -> None:
    """The arguments are what makes a span worth reading; only a secret-bearing
    address gives them up."""
    artifact_id = str(uuid4())

    await _request(("GET", f"/api/v1/artifacts/{artifact_id}"))

    exported = configured.exported()
    assert exported.count(artifact_id) >= 2, "both the URL and the argument keep the id"
    assert "[REDACTED]" not in exported


@pytest.mark.security
async def test_the_widget_socket_s_query_credentials_reach_no_span(configured: Captured) -> None:
    """`?visitor=` resumes a hosted page's conversation and `?token=` is the
    customer's signed visitor token; the socket's span carried both in
    `http.target`, `http.url` and `url.query`, on the pending copy and the final
    span alike, and in the endpoint's arguments."""
    key, visitor = "pk_live_widget", secrets.token_hex(16)
    token = create_artifact_view_token(
        uuid4(), expires_in=timedelta(minutes=5), nonce="n0", live=False, audience="public"
    )

    with (
        TestClient(_instrumented_app()) as client,
        client.websocket_connect(f"/api/v1/embed/{key}/ws?visitor={visitor}&token={token}") as ws,
    ):
        ws.receive_text()

    exported = configured.exported()
    spans = configured.exporter.exported_spans_as_dict(_include_pending_spans=True)
    socket = {
        span["attributes"]["logfire.span_type"]: span["attributes"]["http.url"]
        for span in spans
        if "/embed/" in span["attributes"].get("http.url", "")
    }
    redacted = f"ws://testserver/api/v1/embed/{key}/ws?visitor=[REDACTED]&token=[REDACTED]"
    assert socket == {"pending_span": redacted, "span": redacted}
    assert visitor not in exported and token not in exported
    assert _arguments(configured) == [
        {"public_key": key, "token": "[REDACTED]", "visitor": "[REDACTED]"}
    ]
    assert visitor not in configured.console() and token not in configured.console()


@pytest.mark.security
async def test_a_credential_that_fails_validation_reaches_no_span(configured: Captured) -> None:
    """A `visitor` past its 64 characters is refused, and Logfire records the refusal
    with the rejected value as the error's `input`."""
    visitor = secrets.token_hex(40)

    with (
        TestClient(_instrumented_app()) as client,
        contextlib.suppress(WebSocketDisconnect),
        client.websocket_connect(f"/api/v1/embed/pk_live_widget/ws?visitor={visitor}") as ws,
    ):
        ws.receive_text()

    errors = [
        span["attributes"]["fastapi.arguments.errors"]
        for span in configured.exporter.exported_spans_as_dict()
        if "fastapi.arguments.errors" in span["attributes"]
    ]
    assert errors, "the refusal was not recorded, so this test proves nothing"
    assert visitor not in configured.exported() and visitor not in configured.console()
    assert "[REDACTED]" in errors[0]


@pytest.mark.security
async def test_a_sign_in_s_return_keeps_its_code_and_state_out_of_the_span(
    configured: Captured,
) -> None:
    """The provider sends the browser back with its authorization code and the
    CSRF state in the query; neither is an argument, so the URL is where they were."""
    code, state = secrets.token_urlsafe(32), secrets.token_urlsafe(32)

    await _request(("GET", f"/api/v1/oauth/google/callback?state={state}&code={code}&scope=openid"))

    exported = configured.exported()
    assert code not in exported and state not in exported
    assert "/api/v1/oauth/google/callback?state=[REDACTED]&code=[REDACTED]&scope=openid" in exported
    assert _arguments(configured) == [{"provider": "google"}]


@pytest.mark.security
async def test_an_invitation_handle_is_masked_and_the_rest_of_a_sign_in_kept(
    configured: Captured,
) -> None:
    """The handle redeems the invitation it stands in for; `client` and the desktop
    nonce admit nothing and say which flow this was."""
    handle, nonce = secrets.token_urlsafe(32), secrets.token_hex(16)

    await _request(
        (
            "GET",
            f"/api/v1/oauth/oidc/login?invitation_handle={handle}&client=desktop&desktop_nonce={nonce}",
        )
    )

    exported = configured.exported()
    assert handle not in exported
    assert f"invitation_handle=[REDACTED]&client=desktop&desktop_nonce={nonce}" in exported
    assert _arguments(configured) == [
        {
            "provider": "oidc",
            "invitation_handle": "[REDACTED]",
            "client": "desktop",
            "desktop_nonce": nonce,
        }
    ]


async def test_ordinary_query_parameters_keep_their_values(configured: Captured) -> None:
    """A search, a page and an id in the query are what a span is read for."""
    await _request(("GET", "/api/v1/agents?q=support&skip=50&limit=25"))

    exported = configured.exported()
    assert "/api/v1/agents?q=support&skip=50&limit=25" in exported
    assert "[REDACTED]" not in exported
    assert _arguments(configured) == [{"q": "support", "skip": 50, "limit": 25}]


@pytest.mark.security
@pytest.mark.parametrize("valid", [True, False])
async def test_mfa_request_body_stays_out_of_the_request_trace(configured, valid: bool) -> None:
    challenge = secrets.token_urlsafe(32)
    recovery_code = "e72b0ef84f9457abb8daa890c0775266"
    refused_value = recovery_code * 2
    async with AsyncClient(
        transport=ASGITransport(app=_instrumented_app()), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/auth/mfa/verify",
            json={"challenge": challenge, "code": recovery_code if valid else refused_value},
        )
    assert response.status_code == (200 if valid else 422)
    exported = configured.exported()
    assert "/api/v1/auth/mfa/verify" in exported
    assert challenge not in exported
    assert recovery_code not in exported
    assert challenge not in configured.console()
