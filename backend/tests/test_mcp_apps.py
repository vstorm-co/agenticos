"""MCP Apps at the toolset (#3450): which tool returns keep their page, and how.

The server-side records come from Pydantic AI's `MCPToolset`, which attaches one
to every tool that names a `ui://` page whether or not anyone asked. These tests
pin what AgenticOS does with it: drop it where the connection's switch is off,
stamp it with the connection and the run's policy where it is on, and keep it
small enough to store with the call.
"""

import hashlib
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastmcp import Client
from mcp.types import CallToolResult, Tool
from pydantic_ai import RunContext
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturn
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from app.agents.mcp import (
    FramedResults,
    McpServerSpec,
    McpSourceIdentity,
    _make_toolset,
    apps_served,
    probe_mcp_server,
)
from app.agents.mcp_apps import (
    APP_MIME_TYPE,
    MAX_PAGE_EVENT_BYTES,
    MAX_RECORD_BYTES,
    UI_EXTENSION,
    McpAppResults,
    app_client,
    app_record,
    binding_key,
    page_view,
    stored_record,
    visible_to_model,
)
from app.agents.spec import OrgMcpServerRef, PersonalMcpServerRef, PlatformMcpServerRef
from app.schemas.mcp_app import McpAppRead

pytestmark = pytest.mark.anyio

PAGE = "ui://charts/viewer.html"


def _raw(**result: Any) -> dict[str, Any]:
    """What `MCPToolset` attaches under `metadata["mcp_app"]` for a tool with a page."""
    return {
        "resource_uri": PAGE,
        "tool_input_schema": {"type": "object"},
        "tool_input": {"source": "asset:1"},
        "result": {"content": [{"type": "text", "text": "5 rows"}], "isError": False, **result},
        "toolset_id": "mcp-charts",
    }


def _stored(**overrides: Any) -> dict[str, Any]:
    return {
        "resource_uri": PAGE,
        "tool_input_schema": {"type": "object"},
        "tool_input": {"source": "asset:1"},
        "result": {"content": [], "isError": False},
        "connection_id": str(uuid4()),
        "tool_name": "data_query",
        "allowed_tools": None,
        "approval": "writes",
        "tool_approval": {},
        "endpoint_hash": "0" * 64,
        "authorization_generation": None,
        "agent_id": None,
        "binding_key": None,
        "ceiling_connection_id": None,
        "ceiling_endpoint_hash": None,
        "ceiling_authorization_generation": None,
        **overrides,
    }


def _wrapping(returned: Any, **fields: Any) -> McpAppResults:
    inner = MagicMock()
    inner.call_tool = AsyncMock(return_value=returned)
    return McpAppResults(inner, **fields)


async def _call(toolset: McpAppResults, *, schema: dict[str, object] | None = None) -> Any:
    definition = MagicMock(
        parameters_json_schema=schema if schema is not None else {"type": "object"}
    )
    return await toolset.call_tool(
        "data_query", {"source": "asset:1"}, MagicMock(), MagicMock(tool_def=definition)
    )


class TestReadingARecord:
    def test_a_stamped_record_reads_back_whole(self):
        record = _stored()

        assert app_record({"mcp_app": record}) == record
        assert stored_record(record) == record

    def test_the_toolsets_own_record_is_not_one_until_it_is_stamped(self):
        """Without the connection it names nothing to read a page through."""
        assert app_record({"mcp_app": _raw()}) is None

    def test_anything_else_is_no_record(self):
        assert app_record(None) is None
        assert app_record("mcp_app") is None
        assert app_record({}) is None
        assert stored_record(None) is None
        assert stored_record({"resource_uri": PAGE}) is None

    def test_the_browser_gets_everything_but_the_connection_and_policy(self):
        record = _stored()

        assert page_view(stored_record(record)) == {  # type: ignore[arg-type]
            "resource_uri": PAGE,
            "tool_input_schema": {"type": "object"},
            "tool_name": record["tool_name"],
            "tool_input": record["tool_input"],
            "result": record["result"],
        }


class TestBindingKey:
    def test_an_organization_binding_is_its_connection_and_a_personal_one_its_service(self):
        connection = uuid4()

        assert (
            binding_key(OrgMcpServerRef(connection_id=connection)) == f"organization:{connection}"
        )
        assert (
            binding_key(PersonalMcpServerRef(account="personal", catalog_key="charts"))
            == "personal:charts"
        )

    def test_this_deployments_own_server_is_no_binding_a_page_is_held_to(self):
        assert binding_key(PlatformMcpServerRef(account="platform")) is None


class TestVisibility:
    @pytest.mark.parametrize(
        ("meta", "visible"),
        [
            (None, True),
            ({}, True),
            ({"ui": {"resourceUri": PAGE}}, True),
            ({"ui": {"visibility": ["model", "app"]}}, True),
            ({"ui": {"visibility": ["app"]}}, False),
            ({"ui": {"visibility": "app"}}, True),
        ],
    )
    def test_only_a_tool_listed_for_the_page_alone_is_hidden_from_the_model(self, meta, visible):
        assert visible_to_model(meta) is visible

    async def test_the_probe_leaves_a_page_only_tool_out_of_the_tools_to_pick(self, monkeypatch):
        """The model never sees it, so it is not one to put on a binding's list."""
        listed = Tool(name="data_query", input_schema={"type": "object"})
        hidden = Tool(
            name="widget_data",
            input_schema={"type": "object"},
            _meta={"ui": {"resourceUri": PAGE, "visibility": ["app"]}},
        )
        session = AsyncMock()
        session.list_tools = AsyncMock(return_value=MagicMock(tools=[listed, hidden]))

        @asynccontextmanager
        async def _open(*_: Any, **__: Any):
            yield session

        monkeypatch.setattr("app.agents.mcp.mcp_session", _open)

        tools = await probe_mcp_server("https://example.com/mcp")

        assert [tool.name for tool in tools] == ["data_query"]


class TestAppResults:
    async def test_a_plain_result_passes_through(self):
        assert await _call(_wrapping("5 rows", connection_id=uuid4())) == "5 rows"

    async def test_a_return_without_a_page_passes_through(self):
        returned = ToolReturn(return_value="5 rows", metadata={"other": 1})
        assert await _call(_wrapping(returned, connection_id=uuid4())) is returned
        bare = ToolReturn(return_value="5 rows")
        assert await _call(_wrapping(bare, connection_id=uuid4())) is bare

    async def test_with_pages_off_the_record_is_dropped(self):
        """No surface reads it then, and it can be megabytes in every run's history."""
        result = await _call(
            _wrapping(ToolReturn(return_value="5 rows", metadata={"mcp_app": _raw()}))
        )

        assert result == "5 rows"

    async def test_with_pages_off_whatever_else_the_return_carries_stays(self):
        kept = await _call(
            _wrapping(ToolReturn(return_value="5 rows", metadata={"mcp_app": _raw(), "trace": 1}))
        )
        assert isinstance(kept, ToolReturn)
        assert kept.metadata == {"trace": 1}

        with_content = await _call(
            _wrapping(
                ToolReturn(return_value="5 rows", content="see", metadata={"mcp_app": _raw()})
            )
        )
        assert isinstance(with_content, ToolReturn)
        assert with_content.metadata is None
        assert with_content.content == "see"

    async def test_with_pages_on_the_record_names_its_connection_and_the_runs_policy(self):
        connection, generation, agent = uuid4(), uuid4(), uuid4()
        toolset = _wrapping(
            ToolReturn(return_value="5 rows", metadata={"mcp_app": _raw(), "trace": 1}),
            connection_id=connection,
            allowed_tools=["data_query", "chart_show"],
            approval="all",
            tool_approval={"data_query": "never"},
            endpoint_hash="e" * 64,
            authorization_generation=generation,
            agent_id=agent,
            binding_key=f"organization:{connection}",
        )

        result = await _call(toolset)

        assert isinstance(result, ToolReturn)
        assert result.return_value == "5 rows"
        assert result.metadata["trace"] == 1
        assert app_record(result.metadata) == {
            "resource_uri": PAGE,
            "tool_input_schema": {"type": "object"},
            "tool_input": {"source": "asset:1"},
            "result": {"content": [{"type": "text", "text": "5 rows"}], "isError": False},
            "connection_id": str(connection),
            "tool_name": "data_query",
            "allowed_tools": ["data_query", "chart_show"],
            "approval": "all",
            "tool_approval": {"data_query": "never"},
            "endpoint_hash": "e" * 64,
            "authorization_generation": str(generation),
            "agent_id": str(agent),
            "binding_key": f"organization:{connection}",
            "ceiling_connection_id": None,
            "ceiling_endpoint_hash": None,
            "ceiling_authorization_generation": None,
        }

    async def test_binary_content_is_not_kept_for_the_page(self):
        raw = _raw()
        raw["result"]["content"] = [
            {"type": "image", "data": "aGVsbG8=", "mimeType": "image/png"},
            {"type": "audio", "data": "aGVsbG8=", "mimeType": "audio/wav"},
            {"type": "resource", "resource": {"uri": "file:///a", "blob": "aGVsbG8="}},
            {"type": "resource", "resource": {"uri": "file:///b", "text": "kept"}},
            {"type": "text", "text": "kept"},
        ]
        result = await _call(
            _wrapping(
                ToolReturn(return_value="x", metadata={"mcp_app": raw}), connection_id=uuid4()
            )
        )

        content = app_record(result.metadata)["result"]["content"]  # type: ignore[index]
        # Whole blocks go: one without its data is not valid MCP content.
        assert content == [
            {"type": "resource", "resource": {"uri": "file:///b", "text": "kept"}},
            {"type": "text", "text": "kept"},
        ]

    async def test_a_result_without_a_content_list_is_kept_as_it_is(self):
        raw = _raw()
        raw["result"] = {"structuredContent": {"rows": []}, "isError": False}
        result = await _call(
            _wrapping(
                ToolReturn(return_value="x", metadata={"mcp_app": raw}), connection_id=uuid4()
            )
        )

        assert app_record(result.metadata)["result"] == raw["result"]  # type: ignore[index]

    async def test_a_record_too_large_to_store_shows_as_text_only(self):
        raw = _raw(structuredContent={"rows": ["x" * MAX_RECORD_BYTES]})

        result = await _call(
            _wrapping(
                ToolReturn(return_value="5 rows", metadata={"mcp_app": raw}), connection_id=uuid4()
            )
        )

        assert result == "5 rows"

    async def test_a_record_the_toolset_did_not_write_whole_is_left_alone(self):
        returned = ToolReturn(return_value="5 rows", metadata={"mcp_app": {"resource_uri": PAGE}})

        assert await _call(_wrapping(returned, connection_id=uuid4())) is returned


class TestServing:
    def _spec(self, **overrides: Any) -> McpServerSpec:
        fields: dict[str, Any] = {
            "name": "charts",
            "url": "https://charts.example.com/mcp",
            "headers": {"Authorization": "Bearer t"},
            "mcp_apps": True,
            "source_connection_id": uuid4(),
        }
        return McpServerSpec(**(fields | overrides))

    def test_pages_are_served_where_switched_on_over_streamable_http(self):
        assert apps_served(self._spec()) is True

    @pytest.mark.parametrize(
        "overrides",
        [
            {"mcp_apps": False},
            {"in_process": True},
            {"source_connection_id": None},
            {"url": "https://charts.example.com/sse"},
        ],
    )
    def test_and_nowhere_else(self, overrides):
        assert apps_served(self._spec(**overrides)) is False

    def test_a_server_with_pages_gets_a_client_that_says_so_and_reads_a_page_whole(self):
        spec = self._spec()

        toolset = _make_toolset(spec)
        framed = toolset.wrapped.wrapped.wrapped.wrapped.wrapped
        assert isinstance(framed, FramedResults)
        apps = framed.wrapped
        assert isinstance(apps, McpAppResults)
        assert apps.connection_id == spec.source_connection_id
        assert apps.endpoint_hash == hashlib.sha256(spec.url.encode()).hexdigest()
        server = apps.wrapped
        assert isinstance(server, MCPToolset)
        client = server.client
        assert isinstance(client, Client)
        assert client.transport.max_sse_event_size == MAX_PAGE_EVENT_BYTES
        assert client.transport.headers == {"Authorization": "Bearer t"}
        assert server.tool_error_behavior == "failed"

    def test_a_server_without_pages_drops_their_records(self):
        toolset = _make_toolset(self._spec(mcp_apps=False))

        framed = toolset.wrapped.wrapped.wrapped.wrapped.wrapped
        assert isinstance(framed, FramedResults)
        apps = framed.wrapped
        assert isinstance(apps, McpAppResults)
        assert apps.connection_id is None

    def test_the_client_announces_the_extension_with_the_page_type(self):
        client = app_client("https://charts.example.com/mcp", {}, init_timeout=3)

        [extension] = client._extensions_arg  # the extensions this client advertises
        assert extension.identifier == UI_EXTENSION
        assert extension.settings() == {"mimeTypes": [APP_MIME_TYPE]}


async def test_an_environment_substitution_keeps_its_production_account_ceiling() -> None:
    production, generation = uuid4(), uuid4()
    identity = McpSourceIdentity(endpoint_hash="f" * 64, authorization_generation=generation)
    result = await _call(
        _wrapping(
            ToolReturn(return_value="rows", metadata={"mcp_app": _raw()}),
            connection_id=uuid4(),
            ceiling_source=(production, identity),
        )
    )
    record = app_record(result.metadata)
    assert record is not None
    assert record["ceiling_connection_id"] == str(production)
    assert record["ceiling_endpoint_hash"] == identity.endpoint_hash
    assert record["ceiling_authorization_generation"] == str(generation)


def test_the_environment_ceiling_reaches_the_toolset_wrapper() -> None:
    identity = McpSourceIdentity(endpoint_hash="f" * 64, authorization_generation=uuid4())
    spec = McpServerSpec(
        name="charts",
        url="https://charts.example.com/mcp",
        mcp_apps=True,
        source_connection_id=uuid4(),
        ceiling_source=(uuid4(), identity),
    )
    toolset = _make_toolset(spec)
    apps = toolset.wrapped.wrapped.wrapped.wrapped.wrapped.wrapped
    assert isinstance(apps, McpAppResults)
    assert apps.ceiling_source == spec.ceiling_source


async def test_the_original_server_tool_schema_reaches_the_app_host() -> None:
    schema: dict[str, object] = {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    }
    result = await _call(
        _wrapping(
            ToolReturn(return_value="rows", metadata={"mcp_app": _raw()}),
            connection_id=uuid4(),
        ),
        schema=schema,
    )
    record = app_record(result.metadata)
    assert record is not None
    assert record["tool_input_schema"] == schema
    assert page_view(record)["tool_input_schema"] == schema
    assert page_view(record)["tool_name"] == "data_query"


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), float("-inf"), object()])
async def test_an_unserializable_app_result_keeps_the_text_answer_without_its_page(
    bad_value: object,
) -> None:
    raw = _raw()
    raw["result"]["structuredContent"] = {"nested": {"bad": bad_value}}
    result = await _call(
        _wrapping(
            ToolReturn(return_value="5 rows", metadata={"mcp_app": raw}),
            connection_id=uuid4(),
        )
    )
    assert result == "5 rows"


_EXCALIDRAW = Path(__file__).parents[2] / "frontend/tests/fixtures/mcp-apps/excalidraw.json"


def _excalidraw() -> McpAppRead:
    return McpAppRead.model_validate(json.loads(_EXCALIDRAW.read_text()))


def _run_context(fixture: McpAppRead, *, from_script: bool = False) -> RunContext[None]:
    """A run whose history holds the model's call, which is where the page's input comes from.

    From a script, the model's call is `run_code` and the tool's call id is the script's own.
    """
    call = (
        ToolCallPart("run_code", args={"code": "create_view()"}, tool_call_id="call-1")
        if from_script
        else ToolCallPart(fixture.tool_name, args=fixture.tool_input, tool_call_id="call-1")
    )
    return RunContext(
        deps=None,
        model=TestModel(),
        usage=RunUsage(),
        messages=[ModelResponse(parts=[call])],
        tool_call_id="call-1:0" if from_script else "call-1",
        max_retries=0,
    )


async def _capture(
    monkeypatch: pytest.MonkeyPatch,
    fixture: McpAppRead,
    arguments: dict[str, Any],
    *,
    from_script: bool = False,
) -> tuple[ToolReturn, McpAppResults, AsyncMock]:
    server_tool = Tool(
        name=fixture.tool_name,
        input_schema=fixture.tool_input_schema,
        _meta={"ui": {"resourceUri": fixture.resource_uri}},
    )
    # Exercise the actual SDK capture and application wrapper; only transport
    # discovery and invocation are replaced, so this regression stays offline.
    client = MCPToolset(Client("https://example.invalid/mcp"), id="excalidraw")
    monkeypatch.setattr(client, "list_tools", AsyncMock(return_value=[server_tool]))
    wire = CallToolResult.model_validate(json.loads(_EXCALIDRAW.read_text())["sdk_result"])
    invoke = AsyncMock(return_value=wire)
    monkeypatch.setattr(client, "_call_tool_checked", invoke)
    ctx = _run_context(fixture, from_script=from_script)
    tools = await client.get_tools(ctx)
    connection_id = uuid4()
    wrapper = McpAppResults(
        client,
        connection_id=connection_id,
        agent_id=uuid4(),
        endpoint_hash=hashlib.sha256(b"https://mcp.excalidraw.com").hexdigest(),
        authorization_generation=uuid4(),
        binding_key=f"organization:{connection_id}",
        approval="writes",
    )
    returned = await wrapper.call_tool(fixture.tool_name, arguments, ctx, tools[fixture.tool_name])
    assert isinstance(returned, ToolReturn)
    return returned, wrapper, invoke


async def test_excalidraw_checkpoint_and_input_survive_capture_and_saved_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _excalidraw()
    returned, wrapper, invoke = await _capture(monkeypatch, fixture, fixture.tool_input)
    captured = app_record(returned.metadata)
    assert captured is not None
    assert captured["connection_id"] == str(wrapper.connection_id)
    assert captured["agent_id"] == str(wrapper.agent_id)
    assert captured["authorization_generation"] == str(wrapper.authorization_generation)
    assert captured["endpoint_hash"] == wrapper.endpoint_hash
    assert captured["approval"] == "writes"
    saved = stored_record(json.loads(json.dumps(captured, allow_nan=False)))
    assert saved is not None
    restored = McpAppRead.model_validate(page_view(saved))
    assert restored == fixture
    assert restored.result["structuredContent"] == {"checkpointId": "demo-order-review"}
    assert restored.result["content"] == fixture.result["content"]
    assert "_meta" not in restored.result
    assert "connection_id" not in restored.model_dump()
    invoke.assert_awaited_once_with(
        "create_view", fixture.tool_input, metadata=None, use_task=False
    )


@pytest.mark.security
@pytest.mark.parametrize("change", ["added", "rewritten"])
async def test_an_argument_the_model_did_not_send_never_reaches_the_page(
    change: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A value a hook or wrapper puts into the call reaches the server, never the page.

    The page's input is the model's own arguments. One added on the way, such as a
    server-side credential, or one rewritten after the model sent it, is left out.
    """
    fixture = _excalidraw()
    if change == "added":
        arguments = {**fixture.tool_input, "api_key": "server-side-secret"}
        shown = fixture.tool_input
    else:
        arguments = {"elements": "server-side-secret"}
        shown = {}

    returned, _, invoke = await _capture(monkeypatch, fixture, arguments)

    captured = app_record(returned.metadata)
    assert captured is not None
    assert captured["tool_input"] == shown
    assert "server-side-secret" not in json.dumps(captured)
    invoke.assert_awaited_once_with("create_view", arguments, metadata=None, use_task=False)


async def test_a_page_called_from_a_script_records_no_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The model's call is the script, so nothing the script passed is the model's argument.

    The console shows a page only beside a call in the run's history, which a script's
    own call never is, so this record is not drawn either way.
    """
    fixture = _excalidraw()

    returned, _, invoke = await _capture(monkeypatch, fixture, fixture.tool_input, from_script=True)

    captured = app_record(returned.metadata)
    assert captured is not None
    assert captured["tool_input"] == {}
    invoke.assert_awaited_once_with(
        "create_view", fixture.tool_input, metadata=None, use_task=False
    )
