"""The MCP Apps page of a stored call, and what it relays (#3450).

The refusals are the point: a page reaches only the connection its call was made
through, a person's own connection only for that person, and a tool only as far
as the run that made the call could - its binding's list, the connection's list
as it is now, and its approvals: a gated action waits instead of executing,
and still obeys the agent's current binding.
"""

import asyncio
import base64
import hashlib
import json
from contextlib import asynccontextmanager
from itertools import pairwise
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from mcp.types import Tool, ToolAnnotations
from pydantic_ai.mcp import MCPError

from app.agents.organization_rules import RuleBook
from app.agents.tool_rules import RuleInForce, ToolRule
from app.core.exceptions import (
    AuthorizationError,
    BadRequestError,
    ConflictError,
    ExternalServiceError,
    NotFoundError,
)
from app.core.permissions import AuthContext, OrgRoleName
from app.core.security import create_mcp_app_view_token
from app.db.models.agent import AgentStatus
from app.services import mcp_app as module
from app.services.authz import PrincipalService
from app.services.mcp_app import McpAppService

pytestmark = pytest.mark.anyio

PAGE = "ui://charts/viewer.html"
GENERATION = "6f1c1f4e-1111-4c8a-9a54-0d1e1c1f4e11"
HTML = "<!doctype html><title>chart</title>"


def _ctx(user_id: Any = None) -> AuthContext:
    return AuthContext(user_id=user_id or uuid4(), organization_id=uuid4(), role=OrgRoleName.MEMBER)


def _record(connection_id: Any, **overrides: Any) -> dict[str, Any]:
    return {
        "resource_uri": PAGE,
        "tool_input_schema": {"type": "object"},
        "tool_input": {"source": "asset:1"},
        "result": {"content": [], "isError": False},
        "connection_id": str(connection_id),
        "tool_name": "data_query",
        "allowed_tools": None,
        "approval": "writes",
        "tool_approval": {},
        "endpoint_hash": hashlib.sha256(b"https://charts.example.com/mcp").hexdigest(),
        "authorization_generation": GENERATION,
        "agent_id": None,
        "binding_key": None,
        "ceiling_connection_id": None,
        "ceiling_endpoint_hash": None,
        "ceiling_authorization_generation": None,
        **overrides,
    }


def _connection(ctx: AuthContext, **overrides: Any) -> MagicMock:
    fields: dict[str, Any] = {
        "id": uuid4(),
        "name": "charts",
        "url": "https://charts.example.com/mcp",
        "purpose": "mcp",
        "is_enabled": True,
        "mcp_apps": True,
        "mcp_app_domains": [],
        "scope": "org",
        "user_id": None,
        "organization_id": ctx.organization_id,
        "allowed_tools": None,
        "authorization_generation": UUID(GENERATION),
        "catalog_key": None,
    }
    return MagicMock(**(fields | overrides))


def _tool(name: str, *, meta: dict[str, Any] | None = None, read_only: bool = True) -> Tool:
    return Tool(
        name=name,
        input_schema={"type": "object"},
        annotations=ToolAnnotations(readOnlyHint=read_only),
        _meta=meta,
    )


class FakeServer:
    """The connection's server, as the relay's `MCPToolset` reaches it."""

    def __init__(self, *, tools: list[Tool] | None = None, fail: BaseException | None = None):
        self.tools = tools or []
        self.fail = fail
        self.called: tuple[str, dict[str, Any]] | None = None
        self.read: str | None = None
        self.closed = False
        self.page: dict[str, Any] = {
            "contents": [{"uri": PAGE, "mimeType": "text/html;profile=mcp-app", "text": HTML}]
        }

    async def __aenter__(self) -> FakeServer:
        if self.fail is not None:
            raise self.fail
        return self

    async def __aexit__(self, *_: object) -> None:
        self.closed = True

    async def list_tools(self) -> list[Tool]:
        return self.tools

    async def call_tool_for_app(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.called = (name, arguments)
        return {"content": [], "structuredContent": {"value": 3}, "isError": False}

    async def read_resource_for_app(self, uri: str) -> dict[str, Any]:
        self.read = uri
        return self.page


@pytest.fixture
def world(monkeypatch):
    """A conversation the reader may read, a stored call with a page, and its connection."""
    ctx = _ctx()
    connection = _connection(ctx)
    call = MagicMock(id=uuid4(), message_id=uuid4(), mcp_app=_record(connection.id))
    message = MagicMock(id=call.message_id, conversation_id=uuid4(), run_id=uuid4())
    source_agent = MagicMock(
        id=uuid4(), status=AgentStatus.PUBLISHED.value, current_version_id=uuid4()
    )
    source_run = MagicMock(id=message.run_id, agent_id=source_agent.id)
    server = FakeServer(tools=[_tool("data_query")])
    get_conversation = AsyncMock()
    audit = AsyncMock()
    built: dict[str, Any] = {}

    def _toolset(client: Any, **kwargs: Any) -> FakeServer:
        built.update(client=client, **kwargs)
        return server

    monkeypatch.setattr(
        module.ConversationService,
        "get_conversation",
        lambda self, *a, **k: get_conversation(*a, **k),
    )
    monkeypatch.setattr(module.conversation_repo, "get_app_tool_call", AsyncMock(return_value=call))
    monkeypatch.setattr(
        module.conversation_repo, "get_app_tool_call_by_id", AsyncMock(return_value=call)
    )
    monkeypatch.setattr(module.mcp_connection_repo, "get_by_id", AsyncMock(return_value=connection))
    monkeypatch.setattr(
        module, "resolve_auth_headers", AsyncMock(return_value={"Authorization": "Bearer t"})
    )
    monkeypatch.setattr(module, "MCPToolset", _toolset)
    monkeypatch.setattr(module, "app_client", lambda url, headers, **_: ("client", url, headers))
    monkeypatch.setattr(module, "record_audit", audit)

    async def authorize(*args: object, required: bool, **kwargs: object) -> None:
        if required:
            raise ConflictError(message="Waiting for approval", details={"approval_required": True})

    action_authorizer = AsyncMock(side_effect=authorize)
    monkeypatch.setattr(module, "authorize_app_action", action_authorizer)
    monkeypatch.setattr(PrincipalService, "for_continuation", AsyncMock(return_value=ctx))
    monkeypatch.setattr(module.agent_run_repo, "get_run", AsyncMock(return_value=source_run))
    monkeypatch.setattr(module.agent_repo, "get", AsyncMock(return_value=source_agent))
    source_access = AsyncMock(return_value=True)
    monkeypatch.setattr(module, "resolve_access", source_access)
    monkeypatch.setattr(
        module.conversation_repo, "get_message_by_id", AsyncMock(return_value=message)
    )
    audit_sessions: list[Any] = []

    @asynccontextmanager
    async def _own_session():
        session = MagicMock(name="audit session")
        audit_sessions.append(session)
        yield session

    monkeypatch.setattr(module, "get_db_context", _own_session)
    return MagicMock(
        ctx=ctx,
        connection=connection,
        call=call,
        message=message,
        source_run=source_run,
        source_agent=source_agent,
        source_access=source_access,
        server=server,
        get_conversation=get_conversation,
        audit=audit,
        action_authorizer=action_authorizer,
        audit_sessions=audit_sessions,
        built=built,
        service=McpAppService(MagicMock()),
    )


async def _relay(
    world: Any,
    name: str = "data_query",
    arguments: dict[str, Any] | None = None,
    approval_id: UUID | None = None,
):
    return await world.service.call_tool(
        world.ctx,
        conversation_id=uuid4(),
        message_id=world.call.message_id,
        tool_call_id="call-1",
        name=name,
        arguments=arguments or {},
        approval_id=approval_id,
    )


class TestFrame:
    async def test_a_reader_gets_a_signed_address_on_the_content_origin(self, world):
        frame = await world.service.frame(
            world.ctx,
            conversation_id=uuid4(),
            message_id=world.call.message_id,
            tool_call_id="call-1",
        )

        assert "/api/v1/artifact-content/mcp-app/" in frame.url
        assert world.get_conversation.await_args.kwargs["for_write"] is False

    async def test_a_call_without_a_page_has_none(self, world, monkeypatch):
        monkeypatch.setattr(
            module.conversation_repo, "get_app_tool_call", AsyncMock(return_value=None)
        )

        with pytest.raises(NotFoundError):
            await world.service.frame(
                world.ctx,
                conversation_id=uuid4(),
                message_id=world.call.message_id,
                tool_call_id="call-1",
            )

    async def test_an_unreadable_stored_record_is_no_page(self, world):
        world.call.mcp_app = {"resource_uri": PAGE}

        with pytest.raises(NotFoundError):
            await world.service.frame(
                world.ctx,
                conversation_id=uuid4(),
                message_id=world.call.message_id,
                tool_call_id="call-1",
            )

    async def test_nobody_in_particular_gets_no_page(self, world):
        anonymous = AuthContext(
            user_id=None, organization_id=world.ctx.organization_id, role="member"
        )

        with pytest.raises(NotFoundError):
            await world.service.frame(
                anonymous,
                conversation_id=uuid4(),
                message_id=world.call.message_id,
                tool_call_id="call-1",
            )

    @pytest.mark.parametrize(
        "change",
        [
            {"purpose": "account"},
            {"is_enabled": False},
            {"mcp_apps": False},
            {"organization_id": "another organization"},
        ],
    )
    async def test_a_connection_that_no_longer_shows_pages_here_has_none(self, world, change):
        for key, value in change.items():
            setattr(world.connection, key, value)

        with pytest.raises(NotFoundError):
            await world.service.frame(
                world.ctx,
                conversation_id=uuid4(),
                message_id=world.call.message_id,
                tool_call_id="call-1",
            )

    async def test_a_connection_repointed_at_another_server_has_none(self, world):
        """Its page and tools are another server's, which this call never had."""
        world.connection.url = "https://elsewhere.example.com/mcp"

        with pytest.raises(NotFoundError):
            await world.service.frame(
                world.ctx,
                conversation_id=uuid4(),
                message_id=world.call.message_id,
                tool_call_id="call-1",
            )

    async def test_a_connection_signed_in_again_has_none(self, world):
        """A replaced token or a new sign-in may be another account."""
        world.connection.authorization_generation = uuid4()

        with pytest.raises(NotFoundError):
            await world.service.frame(
                world.ctx,
                conversation_id=uuid4(),
                message_id=world.call.message_id,
                tool_call_id="call-1",
            )

    async def test_a_deleted_connection_has_none(self, world, monkeypatch):
        monkeypatch.setattr(module.mcp_connection_repo, "get_by_id", AsyncMock(return_value=None))

        with pytest.raises(NotFoundError):
            await world.service.frame(
                world.ctx,
                conversation_id=uuid4(),
                message_id=world.call.message_id,
                tool_call_id="call-1",
            )

    async def test_a_persons_own_connection_answers_to_that_person_alone(self, world):
        world.connection.scope = "user"
        world.connection.user_id = uuid4()

        with pytest.raises(NotFoundError):
            await world.service.frame(
                world.ctx,
                conversation_id=uuid4(),
                message_id=world.call.message_id,
                tool_call_id="call-1",
            )

        world.connection.user_id = world.ctx.user_id
        assert await world.service.frame(
            world.ctx,
            conversation_id=uuid4(),
            message_id=world.call.message_id,
            tool_call_id="call-1",
        )


class TestPage:
    async def test_the_page_rechecks_the_readers_current_conversation_access(self, world):
        await world.service.page(self._token(world))

        kwargs = world.get_conversation.await_args.kwargs
        assert world.get_conversation.await_args.args == (world.message.conversation_id,)
        assert kwargs["user_id"] == world.ctx.user_id
        assert kwargs["organization_id"] == world.ctx.organization_id
        assert kwargs["ctx"] is world.ctx

    async def test_a_removed_or_deactivated_member_cannot_reuse_a_signed_page(
        self, world, monkeypatch
    ):
        token = self._token(world)
        monkeypatch.setattr(PrincipalService, "for_continuation", AsyncMock(return_value=None))

        with pytest.raises(NotFoundError):
            await world.service.page(token)
        assert world.server.read is None

    async def test_revoking_conversation_access_revokes_an_existing_signed_page(self, world):
        token = self._token(world)
        world.get_conversation.side_effect = NotFoundError(message="Conversation not found")

        with pytest.raises(NotFoundError):
            await world.service.page(token)
        assert world.server.read is None

    async def test_a_deleted_source_message_cannot_load_a_signed_page(self, world, monkeypatch):
        monkeypatch.setattr(
            module.conversation_repo, "get_message_by_id", AsyncMock(return_value=None)
        )

        with pytest.raises(NotFoundError):
            await world.service.page(self._token(world))
        assert world.server.read is None

    async def test_a_server_that_never_answers_hits_a_deadline_and_closes(self, world, monkeypatch):
        monkeypatch.setattr(module, "RELAY_TIMEOUT_SECS", 0)

        async def never_answers(uri: str) -> dict[str, Any]:
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        world.server.read_resource_for_app = never_answers
        with pytest.raises(ExternalServiceError, match="did not answer in time"):
            await world.service.page(self._token(world))
        assert world.server.closed

    async def test_cancelling_the_request_closes_the_server_and_stays_cancelled(self, world):
        entered = asyncio.Event()

        async def never_answers(uri: str) -> dict[str, Any]:
            entered.set()
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        world.server.read_resource_for_app = never_answers
        task = asyncio.create_task(world.service.page(self._token(world)))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert world.server.closed

    def _token(self, world: Any) -> str:
        from datetime import timedelta

        return create_mcp_app_view_token(
            world.call.id,
            user_id=world.ctx.user_id,
            organization_id=world.ctx.organization_id,
            bridge_nonce="n" * 43,
            expires_in=timedelta(minutes=5),
        )

    async def test_the_page_is_read_from_its_server_with_the_connections_credential(self, world):
        page = await world.service.page(self._token(world))

        assert page.document == module._with_document_bridge(HTML.encode(), "n" * 43)
        assert world.server.read == PAGE
        assert world.built["client"] == (
            "client",
            world.connection.url,
            {"Authorization": "Bearer t"},
        )

    async def test_a_blob_that_is_not_base64_is_no_page_not_a_failure(self, world):
        world.server.page = {
            "contents": [
                {"uri": PAGE, "mimeType": "text/html;profile=mcp-app", "blob": "not*base64"}
            ]
        }

        with pytest.raises(NotFoundError):
            await world.service.page(self._token(world))

    async def test_a_page_sent_as_a_blob_is_decoded(self, world):
        world.server.page = {
            "contents": [
                {
                    "uri": PAGE,
                    "mimeType": "text/html;profile=mcp-app",
                    "blob": base64.b64encode(HTML.encode()).decode(),
                }
            ]
        }

        assert (
            await world.service.page(self._token(world))
        ).document == module._with_document_bridge(HTML.encode(), "n" * 43)

    @pytest.mark.parametrize(
        "contents",
        [
            [],
            [{"uri": PAGE, "mimeType": "text/html", "text": HTML}],
            [{"uri": PAGE, "mimeType": "text/html;profile=mcp-app"}],
            "not a list",
        ],
    )
    async def test_anything_but_an_mcp_apps_page_is_not_served(self, world, contents):
        world.server.page = {"contents": contents}

        with pytest.raises(NotFoundError):
            await world.service.page(self._token(world))

    async def test_a_forged_or_foreign_address_is_refused(self, world):
        with pytest.raises(NotFoundError):
            await world.service.page("not-a-token")

    async def test_an_address_for_a_call_that_is_gone_is_refused(self, world, monkeypatch):
        monkeypatch.setattr(
            module.conversation_repo, "get_app_tool_call_by_id", AsyncMock(return_value=None)
        )

        with pytest.raises(NotFoundError):
            await world.service.page(self._token(world))

    async def test_a_connection_switched_off_since_the_address_was_minted_serves_nothing(
        self, world
    ):
        token = self._token(world)
        world.connection.mcp_apps = False

        with pytest.raises(NotFoundError):
            await world.service.page(token)

    async def test_a_credential_that_no_longer_works_serves_nothing(self, world, monkeypatch):
        monkeypatch.setattr(module, "resolve_auth_headers", AsyncMock(return_value=None))

        with pytest.raises(NotFoundError):
            await world.service.page(self._token(world))


class TestToolCall:
    async def test_a_tool_the_run_could_reach_is_relayed_and_audited(self, world):
        result = await _relay(world, arguments={"widget_id": "w1"})

        assert result["structuredContent"] == {"value": 3}
        assert world.server.called == ("data_query", {"widget_id": "w1"})
        assert world.get_conversation.await_args.kwargs["for_write"] is True
        audit = world.audit.await_args_list[0].kwargs
        assert audit["action"] == "mcp_connection.app_tool_called"
        assert audit["target_id"] == str(world.connection.id)
        assert audit["details"]["tool"] == "data_query"
        assert "widget_id" not in str(audit["details"])
        # In a session of its own, which commits whatever the request does after.
        assert world.audit.await_args_list[0].args[0] is world.audit_sessions[0]
        finished = world.audit.await_args_list[1].kwargs
        assert finished["action"] == "mcp_connection.app_tool_finished"
        assert finished["details"]["attempt_id"] == audit["details"]["attempt_id"]
        assert finished["details"]["outcome"] == "completed"

    async def test_a_call_is_audited_before_it_goes_out(self, world):
        """A server can carry out a write and lose the answer: the entry is there."""

        async def lost(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
            world.audit.assert_awaited_once()
            raise OSError("connection reset after the write")

        world.server.call_tool_for_app = lost

        with pytest.raises(ExternalServiceError):
            await _relay(world)
        assert world.audit.await_count == 2
        assert world.audit.await_args.kwargs["details"]["outcome"] == "unknown"

    async def test_a_refused_tool_is_not_audited_as_called(self, world):
        with pytest.raises(AuthorizationError):
            await _relay(world, name="drop_tables")
        world.audit.assert_not_awaited()

    async def test_a_tool_the_server_does_not_list_is_refused(self, world):
        with pytest.raises(AuthorizationError):
            await _relay(world, name="drop_tables")
        assert world.server.called is None

    async def test_a_tool_listed_for_the_model_alone_is_refused(self, world):
        world.server.tools = [_tool("data_query", meta={"ui": {"visibility": ["model"]}})]

        with pytest.raises(AuthorizationError):
            await _relay(world)

    async def test_a_tool_outside_the_runs_list_is_refused(self, world):
        world.call.mcp_app = _record(world.connection.id, allowed_tools=["chart_show"])

        with pytest.raises(AuthorizationError):
            await _relay(world)
        assert world.server.called is None

    async def test_a_tool_taken_off_the_connections_list_since_is_refused(self, world):
        world.connection.allowed_tools = ["chart_show"]

        with pytest.raises(AuthorizationError):
            await _relay(world)

    async def test_a_page_only_tool_of_the_same_page_is_relayed_though_on_no_list(self, world):
        world.call.mcp_app = _record(world.connection.id, allowed_tools=["data_query"])
        world.connection.allowed_tools = ["data_query"]
        world.server.tools = [
            _tool("widget_data", meta={"ui": {"resourceUri": PAGE, "visibility": ["app"]}})
        ]

        await _relay(world, name="widget_data")

        assert world.server.called == ("widget_data", {})

    async def test_a_page_only_tool_is_refused_once_its_pages_tool_is_off_the_connection(
        self, world
    ):
        """Narrowing the connection's list takes the page's own calls with it."""
        world.connection.allowed_tools = ["chart_show"]
        world.server.tools = [
            _tool("widget_data", meta={"ui": {"resourceUri": PAGE, "visibility": ["app"]}})
        ]

        with pytest.raises(AuthorizationError):
            await _relay(world, name="widget_data")
        assert world.server.called is None

    async def test_a_page_only_tool_of_another_page_is_refused(self, world):
        world.server.tools = [
            _tool(
                "widget_data",
                meta={"ui": {"resourceUri": "ui://other/page.html", "visibility": ["app"]}},
            )
        ]

        with pytest.raises(AuthorizationError):
            await _relay(world, name="widget_data")

    @pytest.mark.security
    async def test_a_write_under_the_writes_policy_waits_for_approval(self, world):
        """A page is not a way around an approval card."""
        world.server.tools = [_tool("data_query", read_only=False)]

        with pytest.raises(ConflictError) as refused:
            await _relay(world)
        assert refused.value.details == {"approval_required": True}
        assert world.server.called is None

    async def test_a_tool_the_binding_always_asks_about_is_refused(self, world):
        world.call.mcp_app = _record(world.connection.id, tool_approval={"data_query": "required"})

        with pytest.raises(ConflictError):
            await _relay(world)

    async def test_a_tool_without_annotations_is_treated_as_a_write(self, world):
        world.server.tools = [Tool(name="data_query", input_schema={"type": "object"})]

        with pytest.raises(ConflictError):
            await _relay(world)


@pytest.mark.security
class TestTheAgentsBindingNow:
    """A page is held to the binding as the agent has it now, as well as to the run's."""

    @pytest.fixture
    def agent(self, world, monkeypatch):
        agent = MagicMock(
            id=uuid4(), status=AgentStatus.PUBLISHED.value, current_version_id=uuid4()
        )
        world.source_agent = agent
        world.source_run.agent_id = agent.id
        key = f"organization:{world.connection.id}"
        world.call.mcp_app = _record(world.connection.id, agent_id=str(agent.id), binding_key=key)
        binding: dict[str, Any] = {"connection_id": str(world.connection.id)}
        version = MagicMock()
        version.spec = {"name": "Analyst", "mcp_servers": [binding]}
        get = AsyncMock(return_value=agent)
        get_version = AsyncMock(return_value=version)
        monkeypatch.setattr(module.agent_repo, "get", get)
        monkeypatch.setattr(module.agent_repo, "get_version", get_version)
        return MagicMock(
            agent=agent, binding=binding, version=version, get=get, get_version=get_version
        )

    async def test_a_tool_the_binding_still_allows_is_relayed(self, world, agent):
        await _relay(world)

        assert world.server.called == ("data_query", {})
        assert agent.get.await_args.args[1] == agent.agent.id
        assert agent.get.await_args.kwargs == {"organization_id": world.ctx.organization_id}
        assert agent.get_version.await_args.args[1] == agent.agent.current_version_id

    async def test_a_tool_taken_off_the_agents_list_since_is_refused(self, world, agent):
        agent.binding["allowed_tools"] = ["chart_show"]

        with pytest.raises(AuthorizationError):
            await _relay(world)
        assert world.server.called is None
        world.audit.assert_not_awaited()

    async def test_approvals_switched_to_all_since_refuse_a_read(self, world, agent):
        """Read-only, and so let through by the run's `writes`: asked about now."""
        agent.binding["approval"] = "all"

        with pytest.raises(ConflictError) as refused:
            await _relay(world)
        assert refused.value.details == {"approval_required": True}

    async def test_a_tool_the_agent_now_always_asks_about_is_refused(self, world, agent):
        agent.binding["tool_approval"] = {"data_query": "required"}

        with pytest.raises(ConflictError):
            await _relay(world)

    async def test_a_page_only_tool_goes_with_its_pages_tool_off_the_agents_list(
        self, world, agent
    ):
        agent.binding["allowed_tools"] = ["chart_show"]
        world.server.tools = [
            _tool("widget_data", meta={"ui": {"resourceUri": PAGE, "visibility": ["app"]}})
        ]

        with pytest.raises(AuthorizationError):
            await _relay(world, name="widget_data")
        assert world.server.called is None

    async def test_loosening_the_agent_since_does_not_loosen_the_run(self, world, agent):
        """Either refusing is a refusal: the run's own approvals still hold."""
        agent.binding["approval"] = "none"
        world.server.tools = [_tool("data_query", read_only=False)]

        with pytest.raises(ConflictError):
            await _relay(world)

    async def test_an_agent_without_the_binding_any_more_lets_the_page_call_nothing(
        self, world, agent
    ):
        agent.version.spec = {"name": "Analyst", "mcp_servers": []}

        with pytest.raises(AuthorizationError):
            await _relay(world)
        assert world.server.called is None

    async def test_the_same_service_as_a_persons_own_binding_is_another_binding(self, world, agent):
        agent.version.spec = {
            "name": "Analyst",
            "mcp_servers": [{"account": "personal", "catalog_key": "charts"}],
        }

        with pytest.raises(AuthorizationError):
            await _relay(world)

    @pytest.mark.parametrize("gone", ["deleted", "archived", "unpublished", "version"])
    async def test_an_agent_that_no_longer_runs_lets_the_page_call_nothing(
        self, world, agent, gone
    ):
        if gone == "deleted":
            agent.get.return_value = None
        elif gone == "archived":
            agent.agent.status = AgentStatus.ARCHIVED.value
        elif gone == "unpublished":
            agent.agent.current_version_id = None
        else:
            agent.get_version.return_value = None

        with pytest.raises(AuthorizationError):
            await _relay(world)
        assert world.server.called is None

    async def test_a_call_made_outside_an_agents_binding_is_held_to_the_run_alone(
        self, world, agent
    ):
        world.call.mcp_app = _record(world.connection.id)

        await _relay(world)

        agent.get.assert_awaited_once()
        assert world.server.called == ("data_query", {})


class TestResourceRead:
    async def test_a_ui_resource_of_the_server_is_relayed(self, world):
        result = await world.service.read_resource(
            world.ctx,
            conversation_id=uuid4(),
            message_id=world.call.message_id,
            tool_call_id="call-1",
            uri="ui://charts/other.html",
        )

        assert result == world.server.page
        assert world.server.read == "ui://charts/other.html"

    @pytest.mark.security
    async def test_a_transcript_reader_cannot_fetch_resources_with_connection_credentials(
        self, world
    ):
        async def participation(*args: object, for_write: bool, **kwargs: object) -> None:
            if for_write:
                raise AuthorizationError(message="Participation required")

        world.get_conversation.side_effect = participation
        with pytest.raises(AuthorizationError):
            await world.service.read_resource(
                world.ctx,
                conversation_id=uuid4(),
                message_id=world.call.message_id,
                tool_call_id="call-1",
                uri="ui://charts/other.html",
            )
        assert world.server.read is None

    @pytest.mark.security
    async def test_resource_access_rechecks_the_source_agents_run_permission(self, world):
        world.source_access.return_value = False
        with pytest.raises(AuthorizationError):
            await world.service.read_resource(
                world.ctx,
                conversation_id=uuid4(),
                message_id=world.call.message_id,
                tool_call_id="call-1",
                uri="ui://charts/other.html",
            )
        assert world.server.read is None

    async def test_any_other_address_is_refused_before_anything_is_read(self, world):
        with pytest.raises(BadRequestError):
            await world.service.read_resource(
                world.ctx,
                conversation_id=uuid4(),
                message_id=world.call.message_id,
                tool_call_id="call-1",
                uri="file:///etc/passwd",
            )
        world.get_conversation.assert_not_awaited()


async def _enter(world: Any, entry: str) -> object:
    """Reach the call's page through one of the ways a reader can."""
    where = {
        "conversation_id": world.message.conversation_id,
        "message_id": world.call.message_id,
        "tool_call_id": "call-1",
    }
    if entry == "frame":
        return await world.service.frame(world.ctx, **where)
    if entry == "page":
        return await world.service.page(TestPage._token(TestPage(), world))
    if entry == "call_tool":
        return await _relay(world)
    if entry == "read_resource":
        return await world.service.read_resource(world.ctx, **where, uri="ui://charts/other.html")
    return await world.service.action_approval(world.ctx, **where, approval_id=uuid4())


ENTRIES = ["frame", "page", "call_tool", "read_resource", "action_approval"]


class TestHiddenCalls:
    """A page is its call's result, so a call its agent's author hid has no page
    for anyone else, however they reach for it."""

    @pytest.fixture
    def sees(self, world, monkeypatch):
        from app.schemas.mcp_app import McpAppApprovalRead

        monkeypatch.setattr(
            module,
            "approval_status",
            AsyncMock(return_value=McpAppApprovalRead(status="pending", can_decide=False)),
        )
        world.message.agent_id = uuid4()
        sees = AsyncMock(return_value=False)
        monkeypatch.setattr(module.AgentRegistryService, "may_see_hidden_calls", sees)
        return sees

    @pytest.mark.security
    @pytest.mark.parametrize("visibility", ["redacted", "private"])
    @pytest.mark.parametrize("entry", ENTRIES)
    async def test_a_hidden_call_s_page_is_gone_for_whoever_did_not_build_the_agent(
        self, world, sees, entry, visibility
    ):
        world.call.ui_visibility = visibility

        with pytest.raises(NotFoundError):
            await _enter(world, entry)

        assert sees.await_args.args == (world.ctx, world.message.agent_id)
        assert world.server.read is None
        world.audit.assert_not_awaited()

    @pytest.mark.parametrize("visibility", ["redacted", "private"])
    @pytest.mark.parametrize("entry", ENTRIES)
    async def test_whoever_may_view_the_agent_s_configuration_still_gets_it(
        self, world, sees, entry, visibility
    ):
        world.call.ui_visibility = visibility
        sees.return_value = True

        assert await _enter(world, entry) is not None

    @pytest.mark.parametrize("entry", ENTRIES)
    async def test_a_shown_call_asks_nobody_who_built_the_agent(self, world, sees, entry):
        world.call.ui_visibility = None

        assert await _enter(world, entry) is not None
        sees.assert_not_awaited()


class TestServerFailures:
    async def test_a_protocol_error_is_the_servers_refusal(self, world):
        world.server.fail = MCPError(message="no", code=-32602)

        with pytest.raises(ExternalServiceError) as failed:
            await _relay(world)
        assert failed.value.details == {"code": -32602}

    async def test_a_network_failure_is_said_once_without_its_text(self, world):
        world.server.fail = OSError("connect to 10.0.0.5 refused")

        with pytest.raises(ExternalServiceError) as failed:
            await _relay(world)
        assert "10.0.0.5" not in str(failed.value.message)

    async def test_a_refusal_raised_inside_the_session_comes_out_as_it_is(self, world):
        world.server.fail = ExceptionGroup(
            "session", [ExceptionGroup("inner", [AuthorizationError(message="This page may not")])]
        )

        with pytest.raises(AuthorizationError):
            await _relay(world)

    async def test_a_group_of_network_failures_is_one_failure(self, world):
        world.server.fail = ExceptionGroup("session", [OSError("reset")])

        with pytest.raises(ExternalServiceError):
            await _relay(world)

    async def test_a_cancellation_is_not_swallowed(self, world):
        world.server.fail = BaseExceptionGroup("session", [asyncio.CancelledError()])

        with pytest.raises(BaseExceptionGroup):
            await _relay(world)


@pytest.mark.security
class TestActionApproval:
    async def test_approval_status_is_scoped_to_the_saved_call_and_participant(
        self, world, monkeypatch
    ):
        from app.schemas.mcp_app import McpAppApprovalRead

        approval_id = uuid4()
        status = AsyncMock(return_value=McpAppApprovalRead(status="pending", can_decide=False))
        monkeypatch.setattr(module, "approval_status", status)
        result = await world.service.action_approval(
            world.ctx,
            conversation_id=world.message.conversation_id,
            message_id=world.call.message_id,
            tool_call_id="call-1",
            approval_id=approval_id,
        )
        assert result.status == "pending"
        assert world.get_conversation.await_args.kwargs["for_write"] is True
        assert status.await_args.kwargs == {"call_id": world.call.id, "approval_id": approval_id}

    async def test_an_approval_is_checked_even_after_policy_is_loosened(self, world):
        approval_id = uuid4()
        await world.service.call_tool(
            world.ctx,
            conversation_id=world.message.conversation_id,
            message_id=world.call.message_id,
            tool_call_id="call-1",
            name="data_query",
            arguments={"widget": "one"},
            approval_id=approval_id,
        )
        kwargs = world.action_authorizer.await_args.kwargs
        assert kwargs["approval_id"] == approval_id
        assert kwargs["required"] is False
        assert kwargs["call"] is world.call
        assert kwargs["arguments"] == {"widget": "one"}

    async def test_a_pending_action_does_not_reach_the_server_or_dispatch_audit(self, world):
        world.server.tools = [_tool("data_query", read_only=False)]
        with pytest.raises(ConflictError):
            await _relay(world)
        assert world.action_authorizer.await_args.kwargs["required"] is True
        assert world.action_authorizer.await_args.kwargs["required_by_org"] is False
        world.audit.assert_not_awaited()
        assert world.server.called is None


@pytest.mark.security
class TestOrganizationRules:
    """A read-only tool the agent lets run, so that only the rule holds it back."""

    @pytest.fixture
    def rule(self, world, monkeypatch):
        """Put one rule about a connection's tool in force for the page's organization."""

        def write(decision: str, connection: Any = world.connection, **fields: Any) -> AsyncMock:
            about = {"source": "mcp", "connection_id": connection.id, "tool": "data_query"}
            in_force = RuleInForce(
                ToolRule.model_validate({"decision": decision, "tool": about, **fields})
            )
            read = AsyncMock(return_value=RuleBook([in_force]))
            monkeypatch.setattr(module, "rules_now", read)
            return read

        return write

    @pytest.mark.parametrize("approved", [False, True])
    async def test_a_refused_call_is_not_made_even_once_approved(self, world, rule, approved):
        read = rule("deny")

        with pytest.raises(AuthorizationError, match="organization does not allow"):
            await _relay(world, approval_id=uuid4() if approved else None)

        world.action_authorizer.assert_not_awaited()
        world.audit.assert_not_awaited()
        assert world.server.called is None
        assert read.await_args.args[1] == world.ctx.organization_id

    async def test_a_rule_that_asks_makes_the_approval_needed(self, world, rule):
        rule("ask")

        with pytest.raises(ConflictError):
            await _relay(world)

        asked = world.action_authorizer.await_args.kwargs
        assert (asked["required"], asked["required_by_org"]) == (True, True)
        assert world.server.called is None

    async def test_a_rule_about_some_arguments_reads_the_pages(self, world, rule):
        rule("deny", when=[{"arguments": ["to"], "test": "emails_outside", "values": ["acme.com"]}])
        world.server.tools = [
            _tool("data_query").model_copy(
                update={
                    "input_schema": {"type": "object", "properties": {"to": {"type": "string"}}}
                }
            )
        ]

        await _relay(world, arguments={"to": "ada@acme.com"})
        assert world.server.called == ("data_query", {"to": "ada@acme.com"})

        with pytest.raises(AuthorizationError):
            await _relay(world, arguments={"to": "ada@elsewhere.com"})

    async def test_another_tool_of_the_server_is_not_held(self, world, rule):
        rule("deny")
        world.server.tools = [_tool("chart_show")]

        await _relay(world, "chart_show")

        assert world.server.called == ("chart_show", {})


@pytest.mark.parametrize(
    "document",
    [
        b"<!doctype html><script>window.serverCode()</script>",
        b"\n<!-- intro -->\n<!DOCTYPE html><html><script>server()</script></html>",
        b"<script>server()</script>",
        b"<html><script>server()</script><!doctype html></html>",
        b"<!doctype html><p>\xff</p>",
    ],
)
def test_navigation_guard_runs_before_server_scripts_and_preserves_original_bytes(
    document: bytes,
) -> None:
    protected = module._with_document_bridge(document, "n" * 43)
    assert (
        protected.replace(
            module._BRIDGE_BOOTSTRAP.replace("__BRIDGE_NONCE__", '"' + "n" * 43 + '"').encode(),
            b"",
            1,
        )
        == document
    )
    assert (
        protected.count(
            module._BRIDGE_BOOTSTRAP.replace("__BRIDGE_NONCE__", '"' + "n" * 43 + '"').encode()
        )
        == 1
    )
    if b"server()" in document:
        assert protected.index(
            module._BRIDGE_BOOTSTRAP.replace("__BRIDGE_NONCE__", '"' + "n" * 43 + '"').encode()
        ) < protected.index(b"server()")
    if b"window.serverCode()" in document:
        assert protected.index(
            module._BRIDGE_BOOTSTRAP.replace("__BRIDGE_NONCE__", '"' + "n" * 43 + '"').encode()
        ) < protected.index(b"window.serverCode()")
    if document.lstrip().lower().startswith(b"<!doctype"):
        assert protected.startswith(document[: document.index(b">") + 1])


class TestActionOutcomes:
    async def test_a_server_error_is_recorded_as_a_completed_error_result(self, world):
        world.server.call_tool_for_app = AsyncMock(return_value={"content": [], "isError": True})
        result = await _relay(world)
        assert result["isError"] is True
        assert world.audit.await_args.kwargs["details"]["outcome"] == "server_error"

    async def test_cancellation_keeps_the_dispatch_receipt_and_records_unknown(self, world):
        entered = asyncio.Event()

        async def waiting(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
            world.audit.assert_awaited_once()
            entered.set()
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        world.server.call_tool_for_app = waiting
        task = asyncio.create_task(_relay(world))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert world.audit.await_args.kwargs["details"]["outcome"] == "unknown"
        assert world.server.closed

    async def test_an_outcome_audit_failure_does_not_fabricate_success(self, world):
        world.audit.side_effect = [None, OSError("audit storage down"), None]
        with pytest.raises(ExternalServiceError):
            await _relay(world)
        assert world.server.called is not None
        assert world.audit.await_args.kwargs["details"]["outcome"] == "unknown"

    async def test_failed_unknown_receipt_keeps_the_original_dispatch_failure(self, world, caplog):
        world.server.call_tool_for_app = AsyncMock(side_effect=OSError("answer lost"))
        world.audit.side_effect = [None, OSError("audit storage down")]
        with pytest.raises(ExternalServiceError):
            await _relay(world)
        assert "Could not record the outcome" in caplog.text


@pytest.mark.parametrize(
    "failure",
    [MCPError(message="secret=hidden-value", code=-32602), OSError("secret=hidden-value")],
)
async def test_remote_failure_text_never_reaches_host_logs(
    world, caplog, failure: Exception
) -> None:
    world.server.fail = failure
    with pytest.raises(ExternalServiceError):
        await _relay(world)
    assert "hidden-value" not in caplog.text
    assert "MCP Apps relay" in caplog.text


@pytest.mark.security
class TestSourceAgentAuthority:
    async def test_a_participant_losing_agent_run_access_cannot_relay(self, world):
        world.source_access.return_value = False
        with pytest.raises(AuthorizationError):
            await _relay(world)
        world.action_authorizer.assert_not_awaited()
        world.audit.assert_not_awaited()
        assert world.server.called is None

    @pytest.mark.parametrize(
        "gone", ["message", "run", "agent", "archived", "unpublished", "message_run"]
    )
    async def test_an_action_without_a_live_source_agent_cannot_relay(
        self, world, monkeypatch, gone
    ):
        if gone == "message":
            monkeypatch.setattr(
                module.conversation_repo, "get_message_by_id", AsyncMock(return_value=None)
            )
        elif gone == "run":
            monkeypatch.setattr(module.agent_run_repo, "get_run", AsyncMock(return_value=None))
        elif gone == "agent":
            monkeypatch.setattr(module.agent_repo, "get", AsyncMock(return_value=None))
        elif gone == "archived":
            world.source_agent.status = AgentStatus.ARCHIVED.value
        elif gone == "unpublished":
            world.source_agent.current_version_id = None
        else:
            world.message.run_id = None
        with pytest.raises(AuthorizationError):
            await _relay(world)
        assert world.server.called is None


@pytest.mark.security
class TestProductionCeiling:
    @pytest.fixture
    def ceiling(self, world, monkeypatch):
        ceiling = _connection(
            world.ctx,
            url="https://production.example.com/mcp",
            allowed_tools=["data_query", "chart_show"],
        )
        world.call.mcp_app = _record(
            world.connection.id,
            binding_key=f"organization:{ceiling.id}",
            allowed_tools=["data_query", "chart_show"],
            ceiling_connection_id=str(ceiling.id),
            ceiling_endpoint_hash=hashlib.sha256(ceiling.url.encode()).hexdigest(),
            ceiling_authorization_generation=str(ceiling.authorization_generation),
        )

        async def lookup(db: object, identifier: UUID):
            return world.connection if identifier == world.connection.id else ceiling

        monkeypatch.setattr(module.mcp_connection_repo, "get_by_id", lookup)
        return ceiling

    async def test_a_test_account_still_obeys_an_unchanged_production_ceiling(self, world, ceiling):
        await _relay(world)
        assert world.server.called == ("data_query", {})

    async def test_a_rule_about_the_production_account_holds_its_test_account(
        self, world, ceiling, monkeypatch
    ):
        about = {"source": "mcp", "connection_id": ceiling.id, "tool": None}
        rule = ToolRule.model_validate({"decision": "deny", "tool": about})
        monkeypatch.setattr(
            module, "rules_now", AsyncMock(return_value=RuleBook([RuleInForce(rule)]))
        )

        with pytest.raises(AuthorizationError):
            await _relay(world)

        assert world.server.called is None

    @pytest.mark.parametrize(
        "change",
        [
            {"is_enabled": False},
            {"purpose": "account"},
            {"scope": "user"},
            {"organization_id": uuid4()},
            {"url": "https://new.example.com/mcp"},
            {"authorization_generation": uuid4()},
            {"allowed_tools": ["chart_show"]},
        ],
    )
    async def test_a_changed_production_ceiling_revokes_the_test_page(self, world, ceiling, change):
        for key, value in change.items():
            setattr(ceiling, key, value)
        with pytest.raises(NotFoundError):
            await _relay(world)
        assert world.server.called is None

    async def test_a_deleted_production_ceiling_revokes_the_test_page(
        self, world, ceiling, monkeypatch
    ):
        async def lookup(db: object, identifier: UUID):
            return world.connection if identifier == world.connection.id else None

        monkeypatch.setattr(module.mcp_connection_repo, "get_by_id", lookup)
        with pytest.raises(NotFoundError):
            await _relay(world)

    async def test_a_new_allowlist_revokes_a_page_recorded_as_unrestricted(self, world, ceiling):
        world.call.mcp_app["allowed_tools"] = None
        with pytest.raises(NotFoundError):
            await _relay(world)

    async def test_a_substituted_account_without_its_ceiling_identity_is_refused(self, world):
        world.call.mcp_app = _record(world.connection.id, binding_key=f"organization:{uuid4()}")
        with pytest.raises(NotFoundError):
            await _relay(world)


@pytest.mark.security
class TestDelegateLoans:
    @pytest.fixture
    def loan(self, world, monkeypatch):
        middle = MagicMock(
            id=uuid4(), status=AgentStatus.PUBLISHED.value, current_version_id=uuid4()
        )
        target = MagicMock(
            id=uuid4(), status=AgentStatus.PUBLISHED.value, current_version_id=uuid4()
        )
        agents = {agent.id: agent for agent in [world.source_agent, middle, target]}
        versions: dict[UUID, Any] = {}

        def version(agent: Any, delegates: list[Any]) -> Any:
            result = MagicMock(id=agent.current_version_id, agent_id=agent.id)
            result.spec = {
                "name": "Loan",
                "subagents": [
                    {"agent_id": str(child.id), "agent_version_id": str(child.current_version_id)}
                    for child in delegates
                ],
                "mcp_servers": [{"connection_id": str(world.connection.id)}],
            }
            versions[result.id] = result
            return result

        root_version = version(world.source_agent, [middle])
        middle_version = version(middle, [target])
        version(target, [])

        async def get_agent(db: object, identifier: UUID, *, organization_id: UUID):
            assert organization_id == world.ctx.organization_id
            return agents.get(identifier)

        async def get_version(db: object, identifier: UUID, *, organization_id: UUID):
            assert organization_id == world.ctx.organization_id
            return versions.get(identifier)

        async def allowed(
            db: object, ctx: AuthContext, agent: Any, *args: object, **kwargs: object
        ) -> bool:
            return agent.id == world.source_agent.id

        monkeypatch.setattr(module.agent_repo, "get", get_agent)
        monkeypatch.setattr(module.agent_repo, "get_version", get_version)
        world.source_access.side_effect = allowed
        world.call.mcp_app = _record(
            world.connection.id,
            agent_id=str(target.id),
            binding_key=f"organization:{world.connection.id}",
        )
        return MagicMock(
            middle=middle,
            target=target,
            agents=agents,
            versions=versions,
            root_version=root_version,
            middle_version=middle_version,
            add_version=version,
        )

    async def test_a_private_grandchild_works_through_the_current_pinned_loan(self, world, loan):
        await _relay(world)
        assert world.server.called == ("data_query", {})
        assert [item.args[2] for item in world.source_access.await_args_list] == [
            world.source_agent,
            loan.target,
        ]

    async def test_removing_the_pin_revokes_the_private_delegates_page(self, world, loan):
        loan.root_version.spec["subagents"] = []
        with pytest.raises(AuthorizationError):
            await _relay(world)
        assert world.server.called is None
        world.audit.assert_not_awaited()

    async def test_direct_delegate_access_still_works_without_a_publishers_loan(self, world, loan):
        loan.root_version.spec["subagents"] = []
        world.source_access.side_effect = None
        world.source_access.return_value = True
        await _relay(world)
        assert world.server.called == ("data_query", {})

    @pytest.mark.parametrize(
        "gone", ["intermediate", "archived", "version", "wrong_agent", "target"]
    )
    async def test_an_invalid_pinned_path_cannot_lend_authority(self, world, loan, gone):
        if gone == "intermediate":
            loan.agents.pop(loan.middle.id)
        elif gone == "archived":
            loan.middle.status = AgentStatus.ARCHIVED.value
        elif gone == "version":
            loan.versions.pop(loan.middle_version.id)
        elif gone == "wrong_agent":
            loan.middle_version.agent_id = uuid4()
        else:
            loan.agents.pop(loan.target.id)
        with pytest.raises(AuthorizationError):
            await _relay(world)
        assert world.server.called is None

    async def test_a_cyclic_pin_graph_finishes_without_lending_unreachable_authority(
        self, world, loan
    ):
        loan.middle_version.spec["subagents"] = [
            {
                "agent_id": str(world.source_agent.id),
                "agent_version_id": str(world.source_agent.current_version_id),
            }
        ]
        with pytest.raises(AuthorizationError):
            await _relay(world)
        assert world.server.called is None

    async def test_an_oversized_pin_graph_is_bounded(self, world, loan):
        chain = (
            [world.source_agent]
            + [
                MagicMock(
                    id=uuid4(), status=AgentStatus.PUBLISHED.value, current_version_id=uuid4()
                )
                for _ in range(63)
            ]
            + [loan.target]
        )
        for parent, child in pairwise(chain):
            loan.agents[parent.id] = parent
            loan.add_version(parent, [child])
        with pytest.raises(AuthorizationError):
            await _relay(world)
        assert world.server.called is None


async def test_frame_bootstrap_nonce_is_unique_and_bound_to_the_signed_address(world) -> None:
    first = await world.service.frame(
        world.ctx,
        conversation_id=world.message.conversation_id,
        message_id=world.call.message_id,
        tool_call_id="call-1",
    )
    second = await world.service.frame(
        world.ctx,
        conversation_id=world.message.conversation_id,
        message_id=world.call.message_id,
        tool_call_id="call-1",
    )
    assert len(first.bridge_nonce) == 43
    assert first.bridge_nonce != second.bridge_nonce
    token = first.url.rsplit("/", 1)[1]
    assert module.verify_special_token(token, "mcp_app_view")["bridge_nonce"] == first.bridge_nonce


@pytest.mark.security
@pytest.mark.parametrize("nonce", [None, "short", "!" * 43])
async def test_a_signed_address_without_a_valid_document_nonce_is_refused(
    world, monkeypatch, nonce: str | None
) -> None:
    payload = {
        "sub": str(world.call.id),
        "uid": str(world.ctx.user_id),
        "org": str(world.ctx.organization_id),
        "bridge_nonce": nonce,
    }
    monkeypatch.setattr(module, "verify_special_token", lambda *args: payload)
    with pytest.raises(NotFoundError):
        await world.service.page("legacy-token")
    assert world.server.read is None


async def test_a_delegate_unpublished_since_the_call_does_not_keep_its_live_binding(
    world, monkeypatch
) -> None:
    target = MagicMock(id=uuid4(), status=AgentStatus.PUBLISHED.value, current_version_id=None)
    world.call.mcp_app = _record(
        world.connection.id,
        agent_id=str(target.id),
        binding_key=f"organization:{world.connection.id}",
    )
    monkeypatch.setattr(
        module.agent_repo, "get", AsyncMock(side_effect=[world.source_agent, target, target])
    )
    with pytest.raises(AuthorizationError):
        await _relay(world)
    assert world.server.called is None


async def test_losing_a_dispatched_result_explicitly_says_its_outcome_is_unknown(world) -> None:
    world.server.call_tool_for_app = AsyncMock(side_effect=OSError("secret remote response"))
    with pytest.raises(ExternalServiceError) as failed:
        await _relay(world)
    assert failed.value.details["outcome"] == "unknown"
    assert (
        failed.value.details["attempt_id"] == world.audit.await_args.kwargs["details"]["attempt_id"]
    )
    assert "Check the server" in failed.value.message
    assert "secret" not in failed.value.message
    world.server.call_tool_for_app.assert_awaited_once()


async def test_the_overall_deadline_keeps_a_dispatched_actions_outcome_unknown(
    world, monkeypatch
) -> None:
    monkeypatch.setattr(module, "RELAY_TIMEOUT_SECS", 0)

    async def waiting(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    world.server.call_tool_for_app = waiting
    with pytest.raises(ExternalServiceError) as failed:
        await _relay(world)
    assert failed.value.details["outcome"] == "unknown"
    assert world.audit.await_args.kwargs["details"]["outcome"] == "unknown"


@pytest.mark.security
class TestServerSharedAppHelpers:
    @pytest.fixture
    def helper(self, world) -> Tool:
        payload = json.loads(
            (
                Path(__file__).parents[2] / "frontend/tests/fixtures/mcp-apps/excalidraw.json"
            ).read_text()
        )
        world.call.mcp_app.update(
            tool_name=payload["tool_name"], resource_uri=payload["resource_uri"]
        )
        helper = Tool.model_validate(payload["app_tools"][0])
        world.server.tools = [helper]
        return helper

    async def test_an_unrestricted_helper_without_annotations_waits_for_approval(
        self, world, helper: Tool
    ) -> None:
        with pytest.raises(ConflictError):
            await _relay(world, name=helper.name, arguments={"json": "{synthetic}"})
        assert world.action_authorizer.await_args.kwargs["required"] is True
        assert world.action_authorizer.await_args.kwargs["arguments"] == {"json": "{synthetic}"}
        assert world.server.called is None
        world.audit.assert_not_awaited()

    async def test_an_approved_helper_dispatches_with_its_exact_one_use_identity(
        self, world, helper: Tool
    ) -> None:
        approval_id = uuid4()
        world.action_authorizer.side_effect = None
        await world.service.call_tool(
            world.ctx,
            conversation_id=world.message.conversation_id,
            message_id=world.call.message_id,
            tool_call_id="call-1",
            name=helper.name,
            arguments={"json": "{synthetic}"},
            approval_id=approval_id,
        )
        assert world.action_authorizer.await_args.kwargs["approval_id"] == approval_id
        assert world.action_authorizer.await_args.kwargs["required"] is True
        assert world.server.called == (helper.name, {"json": "{synthetic}"})

    @pytest.mark.parametrize("layer", ["recorded", "current", "connection"])
    @pytest.mark.parametrize(
        "allowed",
        [[], ["create_view"], ["export_to_excalidraw"], ["create_view", "export_to_excalidraw"]],
    )
    async def test_every_restrictive_list_needs_both_parent_and_helper(
        self, world, helper: Tool, monkeypatch: pytest.MonkeyPatch, layer: str, allowed: list[str]
    ) -> None:
        if layer == "recorded":
            world.call.mcp_app["allowed_tools"] = allowed
        elif layer == "connection":
            world.connection.allowed_tools = allowed
        else:
            monkeypatch.setattr(
                world.service,
                "_current_binding",
                AsyncMock(
                    return_value=module._Binding(
                        allowed_tools=allowed, approval="writes", tool_approval={}
                    )
                ),
            )
        if len(allowed) == 2:
            with pytest.raises(ConflictError):
                await _relay(world, name=helper.name)
            assert world.action_authorizer.await_args.kwargs["required"] is True
        else:
            with pytest.raises(AuthorizationError):
                await _relay(world, name=helper.name)
            world.action_authorizer.assert_not_awaited()
        assert world.server.called is None
        world.audit.assert_not_awaited()

    @pytest.mark.parametrize("uri", [None, "", 42, [], {}, "ui://other/page.html"])
    async def test_an_explicit_invalid_or_other_page_uri_does_not_become_shared(
        self, world, helper: Tool, uri: object
    ) -> None:
        world.server.tools = [
            Tool(
                name=helper.name,
                input_schema=helper.input_schema,
                _meta={"ui": {"visibility": ["app"], "resourceUri": uri}},
            )
        ]
        with pytest.raises(AuthorizationError):
            await _relay(world, name=helper.name)
        world.action_authorizer.assert_not_awaited()
        assert world.server.called is None

    async def test_a_model_only_tool_without_a_page_is_still_refused(
        self, world, helper: Tool
    ) -> None:
        world.server.tools = [
            Tool(
                name=helper.name,
                input_schema=helper.input_schema,
                _meta={"ui": {"visibility": ["model"]}},
            )
        ]
        with pytest.raises(AuthorizationError):
            await _relay(world, name=helper.name)
        world.action_authorizer.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize("binary", [False, True])
def test_an_upstream_page_cannot_exceed_its_reserved_decoded_bytes(binary: bool) -> None:
    document = b"x" * (module.MAX_PAGE_EVENT_BYTES + 1)
    content = {"uri": PAGE, "mimeType": "text/html;profile=mcp-app"}
    content["blob" if binary else "text"] = (
        base64.b64encode(document).decode() if binary else document.decode()
    )
    with pytest.raises(ExternalServiceError, match="exceeds"):
        module._page_document({"contents": [content]})


@pytest.mark.security
def test_an_oversized_encoded_page_is_refused_before_decoding() -> None:
    with pytest.raises(ExternalServiceError, match="exceeds"):
        module._page_document(
            {
                "contents": [
                    {
                        "mimeType": "text/html;profile=mcp-app",
                        "blob": "x" * (module.MAX_PAGE_EVENT_BYTES * 2),
                    }
                ]
            }
        )
