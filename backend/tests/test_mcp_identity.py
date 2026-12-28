"""Outbound member assertions through the MCP Apps relay."""

import json
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import anyio
import httpx
import httpx2
import jwt
import pytest
from fastmcp.client.transports import SSETransport
from pydantic_ai.mcp import MCPToolset

from app.agents import mcp_apps
from app.api.deps import get_db_session
from app.core import maintenance
from app.core.config import settings
from app.db.models.mcp_connection import McpConnection
from app.main import app
from app.services import mcp_app as service
from app.services import mcp_identity as identity
from tests.test_mcp_app_service import _relay
from tests.test_mcp_app_service import world as world

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("mode", ["opted_in", "opted_out", "unverified", "api_key"])
async def test_opted_in_member_sends_fresh_identity_to_the_org_server(world, monkeypatch, mode):
    world.connection.send_identity = mode != "opted_out"
    world.source_run.user_id = uuid4()
    world.source_agent.name = "Charts"
    if mode == "api_key":
        world.ctx = replace(world.ctx, api_key_id=uuid4())
    viewer = SimpleNamespace(
        id=world.ctx.user_id,
        is_active=True,
        email_verified_at=None if mode == "unverified" else datetime.now(UTC),
        email="viewer@example.com",
        full_name="Page Viewer",
    )
    key = identity._new_key(datetime.now(UTC))

    @asynccontextmanager
    async def signing_session():
        yield object()

    monkeypatch.setattr(identity, "get_independent_db_context", signing_session)
    monkeypatch.setattr(
        identity.mcp_connection_repo,
        "get_org_scoped_by_id",
        AsyncMock(return_value=world.connection),
    )
    monkeypatch.setattr(identity.member_repo, "get", AsyncMock(return_value=object()))
    get_user = AsyncMock(return_value=viewer)
    monkeypatch.setattr(identity.user_repo, "get_by_id", get_user)
    monkeypatch.setattr(identity.McpIdentityKeys, "signing_key", AsyncMock(return_value=key))
    audit = AsyncMock()
    monkeypatch.setattr(identity, "record_audit", audit)
    requests = []

    async def server(request):
        assert request.headers["Authorization"] == "Bearer t"
        if request.method != "POST":
            return httpx2.Response(405, headers={"Allow": "POST"})
        message = json.loads(request.content)
        requests.append((message["method"], request.headers))
        if "id" not in message:
            return httpx2.Response(202)
        results = {
            "initialize": {
                "protocolVersion": message.get("params", {}).get("protocolVersion", "2025-03-26"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "charts", "version": "1"},
            },
            "tools/list": {
                "tools": [
                    {
                        "name": "data_query",
                        "inputSchema": {"type": "object"},
                        "annotations": {"readOnlyHint": True},
                    }
                ]
            },
            "tools/call": {"content": [], "structuredContent": {"value": 3}},
        }
        if message["method"] not in results:
            return httpx2.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "error": {"code": -32601, "message": "Method not found"},
                },
            )
        return httpx2.Response(
            200, json={"jsonrpc": "2.0", "id": message["id"], "result": results[message["method"]]}
        )

    build_client = httpx2.AsyncClient

    def mock_client(**kwargs):
        return build_client(transport=httpx2.MockTransport(server), **kwargs)

    monkeypatch.setattr(service, "MCPToolset", MCPToolset)
    monkeypatch.setattr(service, "app_client", mcp_apps.app_client)
    monkeypatch.setattr(mcp_apps.httpx2, "AsyncClient", mock_client)

    result = await _relay(world)
    assert result["structuredContent"] == {"value": 3}
    assert {"initialize", "tools/list", "tools/call"} <= {method for method, _ in requests}
    if mode != "opted_in":
        assert all(identity.IDENTITY_HEADER not in headers for _, headers in requests)
        audit.assert_not_awaited()
        if mode in {"opted_out", "api_key"}:
            get_user.assert_not_awaited()
        return

    public_key = jwt.PyJWK.from_dict(key.public_jwk).key
    seen = set()
    for _, headers in requests:
        token = headers[identity.IDENTITY_HEADER]
        assert jwt.get_unverified_header(token) == {
            "alg": "ES256",
            "typ": identity.IDENTITY_TYPE,
            "kid": str(key.id),
        }
        claims = jwt.decode(
            token,
            public_key,
            algorithms=["ES256"],
            issuer=settings.PUBLIC_BASE_URL,
            audience=world.connection.url,
        )
        assert claims["sub"] == str(viewer.id) != str(world.source_run.user_id)
        assert claims["email"] == viewer.email
        assert claims["name"] == viewer.full_name
        assert claims["org"] == str(world.ctx.organization_id)
        assert claims["agent"] == {"id": str(world.source_agent.id), "name": "Charts"}
        assert claims["run"] == str(world.source_run.id)
        assert claims["surface"] == "page"
        assert claims["nbf"] == claims["iat"]
        assert claims["exp"] - claims["iat"] == identity.TOKEN_LIFETIME_SECONDS
        assert claims["jti"] and claims["jti"] not in seen
        seen.add(claims["jti"])
    assert all(call.args[1] == viewer.id for call in get_user.await_args_list)
    audit.assert_awaited_once()
    assert audit.await_args.kwargs["actor_user_id"] == viewer.id


async def test_public_jwks_publishes_only_public_fields(monkeypatch):
    key = identity._new_key(datetime.now(UTC))
    published = AsyncMock(return_value=[{**key.public_jwk, "d": "private"}])
    monkeypatch.setattr(identity.repo, "published", published)

    async def session():
        yield object()

    monkeypatch.setattr(maintenance, "_verdict", AsyncMock(return_value=(False, None)))
    monkeypatch.setitem(app.dependency_overrides, get_db_session, session)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/.well-known/agenticos/identity-jwks.json")
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == f"public, max-age={identity.JWKS_CACHE_SECONDS}"
        assert response.json() == {"keys": [key.public_jwk]}

        published.return_value = []
        response = await client.get(identity.JWKS_PATH)
        assert response.headers["Cache-Control"] == "public, max-age=0"
        assert response.json() == {"keys": []}


def test_rotate_identity_command_publishes_key_before_activation(monkeypatch):
    from click.testing import CliRunner

    from cli import commands

    first_key = identity._new_key(datetime.now(UTC))
    latest = AsyncMock(return_value=first_key)
    retire = AsyncMock()
    add = AsyncMock()
    monkeypatch.setattr(identity.repo, "lock", AsyncMock())
    monkeypatch.setattr(identity.repo, "latest", latest)
    monkeypatch.setattr(identity.repo, "retire", retire)
    monkeypatch.setattr(identity.repo, "prune", AsyncMock())
    monkeypatch.setattr(identity.repo, "add", add)

    @asynccontextmanager
    async def session():
        yield object()

    monkeypatch.setattr(commands, "get_db_context", session)
    result = CliRunner().invoke(commands.cli, ["keys", "rotate-identity"])
    assert result.exit_code == 0, result.output
    new_key = add.await_args.args[1]
    assert str(new_key.id) in result.output
    assert new_key.active_from >= first_key.active_from + timedelta(
        seconds=identity.JWKS_CACHE_SECONDS
    )
    assert retire.await_args.args[2] == new_key.active_from + timedelta(
        seconds=identity.JWKS_CACHE_SECONDS
        + identity.MAX_TOKEN_LIFETIME_SECONDS
        + identity.VERIFIER_SKEW_SECONDS
    )

    latest.return_value = new_key
    result = CliRunner().invoke(commands.cli, ["keys", "rotate-identity"])
    assert result.exit_code == 1
    assert "already waiting to activate" in result.output
    add.assert_awaited_once()


def _connection(url: str = "https://identity.example/mcp") -> McpConnection:
    return McpConnection(
        id=uuid4(),
        url=url,
        scope="org",
        purpose="mcp",
        organization_id=uuid4(),
        send_identity=True,
        is_enabled=True,
        authorization_generation=uuid4(),
    )


def _signing(monkeypatch, connection, *, member, user, linked=None):
    @asynccontextmanager
    async def signing_session():
        yield object()

    monkeypatch.setattr(identity, "get_independent_db_context", signing_session)
    monkeypatch.setattr(
        identity.mcp_connection_repo, "get_org_scoped_by_id", AsyncMock(return_value=connection)
    )
    monkeypatch.setattr(identity.member_repo, "get", AsyncMock(return_value=member))
    monkeypatch.setattr(identity.user_repo, "get_by_id", AsyncMock(return_value=user))
    monkeypatch.setattr(identity.channel_identity_repo, "get_by_id", AsyncMock(return_value=linked))
    key = identity._new_key(datetime.now(UTC))
    monkeypatch.setattr(identity.McpIdentityKeys, "signing_key", AsyncMock(return_value=key))
    monkeypatch.setattr(identity.repo, "lock", AsyncMock())
    monkeypatch.setattr(identity.repo, "dispatched", AsyncMock(return_value=False))
    audit = AsyncMock()
    monkeypatch.setattr(identity, "record_audit", audit)
    return key, audit


def _verified_user(user_id):
    return SimpleNamespace(
        id=user_id,
        is_active=True,
        email_verified_at=datetime.now(UTC),
        email="member@example.com",
        full_name="Member",
    )


def _claims(token, key, connection):
    return jwt.decode(
        token,
        jwt.PyJWK.from_dict(key.public_jwk).key,
        algorithms=["ES256"],
        issuer=settings.PUBLIC_BASE_URL,
        audience=connection.url,
    )


async def test_a_caller_who_is_not_a_member_gets_the_shared_credential_only(monkeypatch):
    """An app admin may run an agent in an organization they do not belong to: there is
    no member to vouch for, so the MCP request goes unsigned instead of failing (#4267)."""
    connection = _connection()
    _key, audit = _signing(monkeypatch, connection, member=None, user=None)
    dispatch = identity.McpIdentityDispatch.bind(
        connection,
        identity.McpIdentitySubject(uuid4(), connection.organization_id, uuid4(), "dashboard"),
        agent_id=uuid4(),
        agent_name="Ops",
    )
    assert dispatch is not None
    assert await dispatch.issue() is None
    audit.assert_not_awaited()


async def test_a_linked_channel_sender_is_named_on_the_channel_surface(monkeypatch):
    connection = _connection()
    sender = uuid4()
    link_id = uuid4()
    key, audit = _signing(
        monkeypatch,
        connection,
        member=object(),
        user=_verified_user(sender),
        linked=SimpleNamespace(is_active=True, user_id=sender),
    )
    dispatch = identity.McpIdentityDispatch.bind(
        connection,
        identity.McpIdentitySubject(
            sender, connection.organization_id, uuid4(), "channel", channel_identity_id=link_id
        ),
        agent_id=uuid4(),
        agent_name="Ops",
    )
    assert dispatch is not None
    token = await dispatch.issue()
    assert token is not None
    claims = _claims(token, key, connection)
    assert claims["sub"] == str(sender)
    assert claims["surface"] == "channel"
    audit.assert_awaited_once()

    identity.channel_identity_repo.get_by_id.return_value = SimpleNamespace(
        is_active=False, user_id=sender
    )
    with pytest.raises(identity.McpIdentityError):
        await dispatch.issue()


async def test_a_delegated_api_run_rechecks_its_delegation_before_signing(monkeypatch):
    connection = _connection()
    issuer = uuid4()
    key, _audit = _signing(monkeypatch, connection, member=object(), user=_verified_user(issuer))
    check = AsyncMock()
    dispatch = identity.McpIdentityDispatch.bind(
        connection,
        identity.McpIdentitySubject(
            issuer, connection.organization_id, uuid4(), "api", check_delegation=check
        ),
        agent_id=uuid4(),
        agent_name="Ops",
    )
    assert dispatch is not None
    token = await dispatch.issue()
    assert token is not None
    check.assert_awaited_once()
    claims = _claims(token, key, connection)
    assert claims["sub"] == str(issuer)
    assert claims["surface"] == "api"

    check.side_effect = identity.McpIdentityError(message="delegation revoked")
    with pytest.raises(identity.McpIdentityError):
        await dispatch.issue()


def test_https_sse_endpoints_may_receive_member_identity():
    assert identity.supported_endpoint("https://identity.example/mcp")
    assert identity.supported_endpoint("https://identity.example/sse")
    assert not identity.supported_endpoint("http://identity.example/sse")


async def test_an_sse_connection_signs_its_stream_and_its_message_posts(monkeypatch):
    """An HTTPS SSE connection can opt in: the SSE GET and the POSTs to the message
    endpoint the server names on the same origin carry the assertion (#4267)."""
    connection = _connection("https://identity.example/sse")
    sender = uuid4()
    key, _audit = _signing(monkeypatch, connection, member=object(), user=_verified_user(sender))
    dispatch = identity.McpIdentityDispatch.bind(
        connection,
        identity.McpIdentitySubject(sender, connection.organization_id, uuid4(), "dashboard"),
        agent_id=uuid4(),
        agent_name="Ops",
    )
    assert dispatch is not None
    seen: list[httpx2.Request] = []

    async def server(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx2.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=_OneChunkBody(b"event: endpoint\ndata: /messages?sessionId=abc\n\n"),
            )
        return httpx2.Response(200)

    client = mcp_apps._app_http_client(identity=dispatch)
    client._transport = httpx2.MockTransport(server)
    async with client:
        opened = await client.get(connection.url)
        assert b"endpoint" in opened.content
        await client.post("https://identity.example/messages?sessionId=abc")
        # Another path on the same origin was never negotiated, so it is refused.
        with pytest.raises(httpx2.RequestError):
            await client.post("https://identity.example/other?sessionId=abc")
        with pytest.raises(httpx2.RequestError):
            await client.post("https://elsewhere.example/messages?sessionId=abc")
    assert [request.url.path for request in seen] == ["/sse", "/messages"]
    tokens = [request.headers[identity.IDENTITY_HEADER] for request in seen]
    assert tokens[0] != tokens[1]
    assert all(_claims(token, key, connection)["sub"] == str(sender) for token in tokens)
    assert isinstance(
        mcp_apps.app_client(connection.url, {}, init_timeout=1, identity=dispatch).transport,
        SSETransport,
    )


async def test_rotating_before_any_key_exists_activates_the_first_key_at_once(monkeypatch):
    monkeypatch.setattr(identity.repo, "lock", AsyncMock())
    monkeypatch.setattr(identity.repo, "latest", AsyncMock(return_value=None))
    retire = AsyncMock()
    monkeypatch.setattr(identity.repo, "retire", retire)
    monkeypatch.setattr(identity.repo, "prune", AsyncMock())
    add = AsyncMock()
    monkeypatch.setattr(identity.repo, "add", add)

    before = datetime.now(UTC)
    key = await identity.McpIdentityKeys(object()).rotate()

    retire.assert_not_awaited()
    assert add.await_args.args[1] is key
    assert before <= key.active_from <= datetime.now(UTC)


async def test_signing_uses_the_key_another_dispatch_created_while_waiting_for_the_lock(
    monkeypatch,
):
    created = identity._new_key(datetime.now(UTC))
    monkeypatch.setattr(identity.repo, "lock", AsyncMock())
    monkeypatch.setattr(identity.repo, "latest", AsyncMock(side_effect=[None, created]))
    add = AsyncMock()
    monkeypatch.setattr(identity.repo, "add", add)

    assert await identity.McpIdentityKeys(object()).signing_key() is created
    add.assert_not_awaited()


@pytest.mark.parametrize("change", ["scope", "purpose", "organization", "endpoint"])
def test_only_an_https_organization_mcp_connection_of_the_members_org_may_be_bound(change):
    connection = _connection()
    subject = identity.McpIdentitySubject(uuid4(), connection.organization_id, uuid4(), "dashboard")
    if change == "scope":
        connection.scope = "user"
    elif change == "purpose":
        connection.purpose = "portal"
    elif change == "organization":
        connection.organization_id = uuid4()
    else:
        connection.url = "http://identity.example/mcp"

    with pytest.raises(identity.McpIdentityError, match="cannot send member identity"):
        identity.McpIdentityDispatch.bind(connection, subject, agent_id=uuid4(), agent_name="Ops")


def _dispatch(connection, sender):
    dispatch = identity.McpIdentityDispatch.bind(
        connection,
        identity.McpIdentitySubject(sender, connection.organization_id, uuid4(), "dashboard"),
        agent_id=uuid4(),
        agent_name="Ops",
    )
    assert dispatch is not None
    return dispatch


async def test_an_impersonated_session_sends_no_member_assertion(monkeypatch):
    connection = _connection()
    sender = uuid4()
    _key, audit = _signing(monkeypatch, connection, member=object(), user=_verified_user(sender))
    dispatch = _dispatch(connection, sender)
    monkeypatch.setattr(identity, "current_impersonator", lambda: uuid4())

    assert await dispatch.issue() is None
    identity.mcp_connection_repo.get_org_scoped_by_id.assert_not_awaited()
    audit.assert_not_awaited()


async def test_a_failure_while_signing_is_reported_as_an_identity_error(monkeypatch):
    connection = _connection()
    sender = uuid4()
    _signing(monkeypatch, connection, member=object(), user=_verified_user(sender))
    dispatch = _dispatch(connection, sender)
    identity.mcp_connection_repo.get_org_scoped_by_id.side_effect = RuntimeError("db down")

    with pytest.raises(identity.McpIdentityError, match="Could not sign"):
        await dispatch.issue()


@pytest.mark.parametrize(
    "change", ["missing", "disabled", "archived", "opted_out", "moved", "reauthorized"]
)
async def test_a_connection_whose_identity_consent_changed_is_refused(monkeypatch, change):
    connection = _connection()
    sender = uuid4()
    _key, audit = _signing(monkeypatch, connection, member=object(), user=_verified_user(sender))
    dispatch = _dispatch(connection, sender)
    if change == "missing":
        identity.mcp_connection_repo.get_org_scoped_by_id.return_value = None
    elif change == "disabled":
        connection.is_enabled = False
    elif change == "archived":
        connection.archived_at = datetime.now(UTC)
    elif change == "opted_out":
        connection.send_identity = False
    elif change == "moved":
        connection.url = "https://elsewhere.example/mcp"
    else:
        connection.authorization_generation = uuid4()

    with pytest.raises(identity.McpIdentityError, match="identity consent changed"):
        await dispatch.issue()
    audit.assert_not_awaited()


async def test_a_deactivated_member_account_is_refused(monkeypatch):
    connection = _connection()
    sender = uuid4()
    user = _verified_user(sender)
    user.is_active = False
    _key, audit = _signing(monkeypatch, connection, member=object(), user=user)
    dispatch = _dispatch(connection, sender)

    with pytest.raises(identity.McpIdentityError, match="no longer active"):
        await dispatch.issue()
    audit.assert_not_awaited()


@asynccontextmanager
async def _noop_acm():
    yield "read", "write"


async def test_agent_transports_carry_the_member_assertion_on_sse_and_http(monkeypatch):
    import mcp.client.sse as sse_mod
    import mcp.client.streamable_http as http_mod

    from app.agents.mcp import _mcp_transport

    connection = _connection()
    dispatch = _dispatch(connection, uuid4())
    sse_calls: list[dict] = []

    def sse_client(url, headers=None, timeout=None, **options):
        sse_calls.append(options)
        return _noop_acm()

    clients: list = []

    def streamable_http_client(url, *, http_client=None):
        clients.append(http_client)
        return _noop_acm()

    monkeypatch.setattr(sse_mod, "sse_client", sse_client)
    monkeypatch.setattr(http_mod, "streamable_http_client", streamable_http_client)

    async with _mcp_transport("https://identity.example/sse", None, timeout=5.0, identity=dispatch):
        pass
    async with _mcp_transport(connection.url, None, timeout=5.0, identity=dispatch):
        pass

    factory = sse_calls[0]["httpx_client_factory"]
    assert factory.keywords == {"identity": dispatch}
    assert clients[0].event_hooks["request"], "the streamable client signs each request"


async def test_a_probe_of_an_identity_server_signs_its_requests(monkeypatch):
    from app.agents import mcp as agents_mcp

    connection = _connection()
    dispatch = _dispatch(connection, uuid4())
    probe = AsyncMock(return_value=[])
    monkeypatch.setattr(agents_mcp, "probe_mcp_server", probe)
    monkeypatch.setattr(agents_mcp, "_answered_recently", lambda key: False)
    monkeypatch.setattr(agents_mcp, "_note_answer", lambda key: None)
    signed = agents_mcp.McpServerSpec(name="ops", url=connection.url, identity=dispatch)
    plain = agents_mcp.McpServerSpec(name="plain", url="https://plain.example/mcp")

    results = await agents_mcp.probe_toolsets([signed, plain])

    assert all(toolset is not None for _, toolset in results)
    assert probe.await_args_list[0].kwargs == {"identity": dispatch}
    assert probe.await_args_list[1].args == (plain.url, plain.headers)
    assert probe.await_args_list[1].kwargs == {}


@pytest.mark.parametrize("missing", ["message", "run_id", "run", "agent"])
async def test_a_page_without_its_source_run_or_agent_sends_no_viewer_identity(
    world, monkeypatch, missing
):
    world.connection.send_identity = True
    if missing == "message":
        monkeypatch.setattr(
            service.conversation_repo, "get_message_by_id", AsyncMock(return_value=None)
        )
    elif missing == "run_id":
        world.message.run_id = None
    elif missing == "run":
        monkeypatch.setattr(service.agent_run_repo, "get_run", AsyncMock(return_value=None))
    else:
        monkeypatch.setattr(service.agent_repo, "get", AsyncMock(return_value=None))

    result = await world.service._viewer_identity(
        world.ctx, world.call, world.call.mcp_app, world.connection
    )

    assert result is None


async def test_a_page_viewer_is_bound_to_the_source_run(world):
    world.connection.send_identity = True

    result = await world.service._viewer_identity(
        world.ctx, world.call, world.call.mcp_app, world.connection
    )

    assert result is not None
    assert result.subject.run_id == world.source_run.id


class _OneChunkBody(httpx2.AsyncByteStream):
    """An unbuffered stream, as a real SSE response is (a `content=` body is preloaded)."""

    def __init__(self, chunk: bytes) -> None:
        self._chunk = chunk

    async def __aiter__(self):
        yield self._chunk

    async def aclose(self) -> None:
        return None


class _OpenSseBody(httpx2.AsyncByteStream):
    def __init__(self, queue):
        self._queue = queue

    async def __aiter__(self):
        yield b"event: endpoint\ndata: /messages/?session_id=abc\n\n"
        while True:
            yield await self._queue.receive()

    async def aclose(self) -> None:
        return None


async def test_an_sse_grant_checks_the_stream_and_the_negotiated_messages_separately():
    """The stream must be the consented URL and messages must go to the endpoint the
    server negotiated on it, including after the server names another one (#4267)."""
    sent: list[tuple[str, str]] = []
    holder: dict = {}

    async def server(request):
        sent.append((request.method, str(request.url)))
        if request.method == "GET":
            send, receive = anyio.create_memory_object_stream(10)
            holder["send"] = send
            return httpx2.Response(
                200, headers={"content-type": "text/event-stream"}, stream=_OpenSseBody(receive)
            )
        return httpx2.Response(202)

    client = mcp_apps._app_http_client(endpoint="https://identity.example/sse")
    client._transport = httpx2.MockTransport(server)
    async with client:
        async with client.stream("GET", "https://identity.example/sse") as stream:
            chunks = stream.aiter_bytes()
            await anext(chunks)
            # Before the negotiated endpoint is known, and anywhere else on the origin.
            with pytest.raises(httpx2.RequestError, match="negotiated message endpoint"):
                await client.post("https://identity.example/elsewhere", json={})
            await client.post("https://identity.example/messages/?session_id=abc", json={})
            # The server moves the message channel: only the new destination is granted.
            await holder["send"].send(
                b": keep-alive\n\nevent: message\ndata: {}\n\n"
                b"event: endpoint\ndata: /messages/?session_id=def\n\n"
            )
            await anext(chunks)
            with pytest.raises(httpx2.RequestError, match="negotiated message endpoint"):
                await client.post("https://identity.example/messages/?session_id=abc", json={})
            await client.post("https://identity.example/messages/?session_id=def", json={})
        # The stream itself may not be redirected to another path on the origin.
        with pytest.raises(httpx2.RequestError, match="consented stream"):
            await client.get("https://identity.example/sse/redirected")

    assert ("POST", "https://identity.example/elsewhere") not in sent
    assert ("GET", "https://identity.example/sse/redirected") not in sent
    assert sent.count(("POST", "https://identity.example/messages/?session_id=abc")) == 1
    assert sent.count(("POST", "https://identity.example/messages/?session_id=def")) == 1


async def test_an_sse_endpoint_event_on_another_origin_grants_nothing():
    grant = mcp_apps._SseGrant(httpx2.URL("https://identity.example/sse"))
    grant.negotiate(grant.stream, "https://other.example/messages/?session_id=abc")
    assert grant.messages is None
    grant.negotiate(grant.stream, "/messages/?session_id=abc")
    assert grant.messages == httpx2.URL("https://identity.example/messages/?session_id=abc")


async def test_an_sse_endpoint_event_split_inside_a_crlf_is_still_read():
    """A chunk boundary between CR and LF must not end the event early, which would
    drop the endpoint and refuse every message on that connection."""

    class _Split(httpx2.AsyncByteStream):
        async def __aiter__(self):
            yield b"event: endpoint\r"
            yield b"\ndata: /messages/?session_id=abc\r"
            yield b"\n\r\n"

    url = httpx2.URL("https://identity.example/sse")
    grant = mcp_apps._SseGrant(url)
    body = [chunk async for chunk in mcp_apps._SseEndpointWatch(_Split(), grant, url)]
    assert b"".join(body) == b"event: endpoint\r\ndata: /messages/?session_id=abc\r\n\r\n"
    assert grant.messages == httpx2.URL("https://identity.example/messages/?session_id=abc")


def test_no_dispatch_without_a_subject_or_without_the_opt_in():
    connection = _connection()
    assert (
        identity.McpIdentityDispatch.bind(connection, None, agent_id=uuid4(), agent_name="Ops")
        is None
    )
    connection.send_identity = False
    subject = identity.McpIdentitySubject(uuid4(), connection.organization_id, uuid4(), "dashboard")
    assert (
        identity.McpIdentityDispatch.bind(connection, subject, agent_id=uuid4(), agent_name="Ops")
        is None
    )
