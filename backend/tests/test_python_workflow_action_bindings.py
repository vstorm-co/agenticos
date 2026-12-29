"""A Python action has the same version, resource grants and export boundary as a canvas step."""

from dataclasses import replace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models.mcp_connection import McpConnection
from app.db.models.workflow_run import NodeRun
from app.repositories import virtual_table_repo
from app.services import agent_registry
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.mcp_connection import McpConnectionService
from app.services.workflow_execution.script_calls import configured_step
from app.services.workflow_registry import WorkflowRegistryService, _table_references
from app.workflows.contracts.io import Binding, LiteralValue, TableIORef
from app.workflows.contracts.payload import json_byte_size
from app.workflows.graph.errors import GraphValidationError
from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph
from app.workflows.graph.portable import portable
from app.workflows.graph.validate import graph_size_problems, validate_graph
from app.workflows.nodes import _model_step
from app.workflows.python_actions import (
    PYTHON_ACTIONS,
    ActionBinding,
    PythonActionsConfig,
    action_resource_problems,
    catalog_call_names,
    resolve_workflow_tools,
    without_resolved_tools,
)

pytestmark = pytest.mark.anyio


def _script(actions: object) -> WorkflowGraph:
    step = NodeInstance(
        id=uuid4(),
        definition_id=PYTHON_ACTIONS,
        definition_version=1,
        config={"code": "args", "actions": actions},
        layout=NodePosition(x=0, y=0),
    )
    return WorkflowGraph(entry_node_id=step.id, nodes=(step,))


def _ctx() -> Principal:
    return Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


@pytest.mark.security
def test_direct_action_settings_cannot_be_stored_in_the_generated_binding() -> None:
    with pytest.raises(ValidationError, match="receives its configuration in each call"):
        ActionBinding(type="debug.echo", direct=True, config={"message": "fixed"})


def test_catalog_names_keep_older_action_versions_explicit() -> None:
    original = ActionBinding(type="debug.echo").definition()
    newer = replace(original, version=original.version + 1)
    assert catalog_call_names([newer, original], original.scopes) == {
        (original.id, original.version): f"workflow__debug_echo__v{original.version}",
        (newer.id, newer.version): "workflow__debug_echo",
    }


async def test_a_saved_alias_matching_a_generated_suffix_keeps_its_own_action(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession
) -> None:
    monkeypatch.setattr(McpConnectionService, "list_usable", AsyncMock(return_value=[]))
    wait = {"type": "flow.wait", "config": {"seconds": 5}}
    graph = _script({"workflow__debug_echo": wait})
    frozen = await resolve_workflow_tools(mock_db_session, _ctx(), graph)
    first = PythonActionsConfig.model_validate(frozen.nodes[0].config)
    generated = next(
        alias for alias, binding in first.resolved_tools.items() if binding.type == "debug.echo"
    )
    frozen = await resolve_workflow_tools(
        mock_db_session, _ctx(), _script({"workflow__debug_echo": wait, generated: wait})
    )
    second = PythonActionsConfig.model_validate(frozen.nodes[0].config)
    assert second.action(generated) == ActionBinding.model_validate(wait)
    assert generated not in second.resolved_tools
    assert sum(binding.type == "debug.echo" for binding in second.resolved_tools.values()) == 1
    assert set(second.actions).isdisjoint(second.resolved_tools)


async def test_runtime_bound_settings_and_unnamed_empty_steps_are_not_frozen(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession
) -> None:
    monkeypatch.setattr(McpConnectionService, "list_usable", AsyncMock(return_value=[]))
    graph = _script({})
    script = graph.nodes[0]
    table = script.model_copy(
        update={
            "id": uuid4(),
            "definition_id": "table.record.get",
            "label": "Runtime table",
            "config": {},
        }
    )
    link = script.model_copy(
        update={"id": uuid4(), "definition_id": "flow.resume_link", "config": {}}
    )
    table_ref = TableIORef(table_id=uuid4(), schema_version=1)
    graph = graph.model_copy(
        update={
            "nodes": (script, table, link),
            "bindings": (
                Binding(
                    target_node_id=table.id,
                    target_field="table",
                    source=LiteralValue(value=table_ref.model_dump(mode="json")),
                ),
            ),
        }
    )
    frozen = await resolve_workflow_tools(mock_db_session, _ctx(), graph)
    config = PythonActionsConfig.model_validate(frozen.node_by_id[script.id].config)
    assert config.action("step__runtime_table") is None
    assert config.action("step__flow_resume_link") is None
    assert config.action("workflow__table_record_get") == ActionBinding(
        type="table.record.get", direct=True
    )
    assert config.action("workflow__flow_resume_link") == ActionBinding(
        type="flow.resume_link", direct=True
    )


@pytest.mark.security
async def test_discovered_mcp_names_must_fit_the_native_tool_contract(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession
) -> None:
    connection = McpConnection(
        id=uuid4(),
        name="tools",
        is_enabled=True,
        last_tools=[{"name": ""}, {"name": "x" * 201}, {"name": 123}, {"name": "echo"}],
    )
    monkeypatch.setattr(McpConnectionService, "list_usable", AsyncMock(return_value=[connection]))
    frozen = await resolve_workflow_tools(mock_db_session, _ctx(), _script({}))
    config = PythonActionsConfig.model_validate(frozen.nodes[0].config)
    assert {
        alias: binding.config["tool"]
        for alias, binding in config.resolved_tools.items()
        if binding.type == "mcp.call" and not binding.direct
    } == {"mcp__tools__echo": "echo"}


@pytest.mark.security
async def test_all_script_toolsets_share_the_workflow_storage_budget(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession
) -> None:
    monkeypatch.setattr(McpConnectionService, "list_usable", AsyncMock(return_value=[]))
    graph = _script({})
    frozen = await resolve_workflow_tools(mock_db_session, _ctx(), graph)
    one_toolset_bytes = json_byte_size([frozen.nodes[0].config["resolved_tools"]], limit=2**63 - 1)
    monkeypatch.setattr(settings, "WORKFLOW_RUN_MAX_INLINE_RESULT_BYTES", one_toolset_bytes)
    assert await resolve_workflow_tools(mock_db_session, _ctx(), graph) == frozen
    second = graph.nodes[0].model_copy(update={"id": uuid4()})
    with pytest.raises(GraphValidationError) as refused:
        await resolve_workflow_tools(
            mock_db_session, _ctx(), graph.model_copy(update={"nodes": (*graph.nodes, second)})
        )
    assert refused.value.details["fields"] == [
        {
            "field": "nodes",
            "message": "The available Python toolsets exceed the workflow run storage limit",
        }
    ]
    assert all("resolved_tools" not in node.config for node in graph.nodes)


async def test_automatic_tools_freeze_catalog_connections_and_configured_steps(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession
) -> None:
    ctx = _ctx()
    github, other_github = uuid4(), uuid4()
    rows = [
        McpConnection(
            id=github,
            name="GitHub Work",
            is_enabled=True,
            allowed_tools=["search-issues", "search.issues"],
            last_tools=[{"name": name} for name in ("search-issues", "search.issues", "deploy")],
        ),
        McpConnection(
            id=other_github,
            name="github-work",
            is_enabled=True,
            last_tools=[{"name": "search-issues"}],
        ),
        McpConnection(
            id=uuid4(), name="disabled", is_enabled=False, last_tools=[{"name": "search"}]
        ),
        McpConnection(id=uuid4(), name="untested", is_enabled=True),
    ]
    usable = AsyncMock(return_value=rows)
    monkeypatch.setattr(McpConnectionService, "list_usable", usable)
    graph = _script({"workflow__debug_echo": {"type": "flow.wait", "config": {"seconds": 5}}})
    original = graph.nodes[0]
    script = original.model_copy(update={"config": {**original.config, "use_workflow_tools": True}})
    echo = original.model_copy(
        update={
            "id": uuid4(),
            "definition_id": "debug.echo",
            "label": "Demo echo",
            "config": {"message": "configured"},
        }
    )
    graph = graph.model_copy(update={"nodes": (script, echo)})

    frozen = await resolve_workflow_tools(mock_db_session, ctx, graph)
    tools = PythonActionsConfig.model_validate(frozen.nodes[0].config)
    usable.assert_awaited_once_with(ctx)
    assert tools.actions["workflow__debug_echo"].type == "flow.wait"
    assert tools.action("step__demo_echo") == ActionBinding(
        type="debug.echo", config={"message": "configured"}
    )
    assert any(
        name.startswith("workflow__debug_echo__") and action.type == "debug.echo"
        for name, action in tools.resolved_tools.items()
    )
    mcp = {
        name: action.config
        for name, action in tools.resolved_tools.items()
        if action.type == "mcp.call" and not action.direct
    }
    assert mcp[f"mcp__github_work__{other_github.hex[:12]}__search_issues"]["connection_id"] == str(
        other_github
    )
    assert {
        str(config["tool"]) for config in mcp.values() if config["connection_id"] == str(github)
    } == {"search-issues", "search.issues"}
    assert len(mcp) == 3
    assert without_resolved_tools(frozen) == graph
    assert portable(frozen) == portable(graph)


async def test_a_saved_alias_only_renames_catalog_functions_in_its_own_script(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession
) -> None:
    monkeypatch.setattr(McpConnectionService, "list_usable", AsyncMock(return_value=[]))
    graph = _script({})
    plain = graph.nodes[0]
    legacy = plain.model_copy(
        update={
            "id": uuid4(),
            "config": {
                "code": "args",
                "actions": {
                    "workflow__debug_echo": {"type": "flow.wait", "config": {"seconds": 5}}
                },
            },
        }
    )
    frozen = await resolve_workflow_tools(
        mock_db_session, _ctx(), graph.model_copy(update={"nodes": (plain, legacy)})
    )
    plain_config = PythonActionsConfig.model_validate(frozen.node_by_id[plain.id].config)
    legacy_config = PythonActionsConfig.model_validate(frozen.node_by_id[legacy.id].config)
    assert plain_config.action("workflow__debug_echo") == ActionBinding(
        type="debug.echo", direct=True
    )
    assert legacy_config.action("workflow__debug_echo") == ActionBinding(
        type="flow.wait", config={"seconds": 5}
    )
    assert any(
        name.startswith("workflow__debug_echo__") and binding.type == "debug.echo"
        for name, binding in legacy_config.resolved_tools.items()
    )


@pytest.mark.parametrize("legacy_opt_out", [False, True])
async def test_tools_resolve_automatically_and_keep_saved_bindings(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession, legacy_opt_out: bool
) -> None:
    monkeypatch.setattr(McpConnectionService, "list_usable", AsyncMock(return_value=[]))
    graph = _script({"echo": {"type": "debug.echo"}})
    if legacy_opt_out:
        step = graph.nodes[0]
        step = step.model_copy(update={"config": {**step.config, "use_workflow_tools": False}})
        graph = graph.model_copy(update={"nodes": (step,)})
    frozen = await resolve_workflow_tools(mock_db_session, _ctx(), graph)
    config = PythonActionsConfig.model_validate(frozen.nodes[0].config)
    assert config.action("workflow__table_record_get") == ActionBinding(
        type="table.record.get", direct=True
    )
    assert config.action("echo") == ActionBinding(type="debug.echo")


async def test_catalog_offers_callable_actions_and_decisions_but_not_graph_wiring(
    mock_db_session: AsyncSession,
):
    catalog = await WorkflowRegistryService(mock_db_session).node_catalog()
    offered = {entry.id for entry in catalog.items if entry.python_callable}
    assert "flow.await_reply" in offered
    names = {entry.id: entry.python_name for entry in catalog.items}
    assert names["table.record.get"] == "workflow__table_record_get"
    assert names["agent.run"] == "workflow__agent_run"
    assert names["trigger.manual"] is None
    assert {
        "mcp.call",
        "agent.run",
        "workflow.run",
        "flow.wait",
        "knowledge.search",
        "table.record.upsert",
        "human.approval",
        "ai.classify",
        "table.record.exists",
    } <= offered
    assert (
        not {
            PYTHON_ACTIONS,
            "core.input",
            "trigger.manual",
            "core.output",
            "webhook.respond",
            "control.foreach",
            "logic.switch",
            "error.handle",
        }
        & offered
    )


@pytest.mark.parametrize("alias", ["args", "_private", "is", "len", "a.b", "3times", "é"])
def test_action_names_must_be_callable_python_identifiers(alias: str):
    with pytest.raises(ValidationError, match="function name"):
        PythonActionsConfig.model_validate(
            {"code": "args", "actions": {alias: {"type": "debug.echo"}}}
        )


@pytest.mark.parametrize(
    ("binding", "problem"),
    [
        ({"type": "debug.echo", "version": 500}, "Unknown version"),
        ({"type": "trigger.manual"}, "not callable"),
        ({"type": PYTHON_ACTIONS}, "not callable"),
        ({"type": "table.record.get", "config": {}}, "table"),
        ({"type": "flow.resume_link", "config": {"extra": True}}, "no configuration"),
    ],
)
def test_invalid_or_graph_only_bindings_are_refused(binding: dict, problem: str):
    with pytest.raises(ValidationError, match=problem):
        ActionBinding.model_validate(binding)


def test_a_timer_and_a_configless_action_can_be_bound():
    wait = ActionBinding(type="flow.wait", config={"seconds": 2}).binding_config()
    assert wait is not None and wait.model_dump()["seconds"] == 2
    assert ActionBinding(type="flow.resume_link").binding_config() is None


def test_direct_actions_validate_table_and_agent_settings_alongside_inputs():
    table = TableIORef(table_id=uuid4(), schema_version=1)
    table_call = ActionBinding(type="table.record.get", direct=True)
    config, inputs = table_call.resolve_call(
        {"table": table.model_dump(mode="json"), "external_id": "ticket-1"}
    )
    assert config is not None and config.model_dump()["table"] == table.model_dump()
    assert inputs is not None and inputs.model_dump()["external_id"] == "ticket-1"

    agent = {"agent_id": str(uuid4()), "version_id": str(uuid4())}
    agent_call = ActionBinding(type="agent.run", direct=True)
    config, inputs = agent_call.resolve_call({"agent": agent, "prompt": "Hello"})
    assert config is not None and config.model_dump(mode="json")["agent"] == {
        **agent,
        "follow_live": False,
    }
    assert inputs is not None and inputs.model_dump()["prompt"] == "Hello"
    with pytest.raises(ValueError, match="monetary_terms"):
        agent_call.resolve_call({"agent": agent, "prompt": "Hello", "monetary_terms": {}})
    with pytest.raises(ValueError, match="Pick an agent"):
        agent_call.resolve_call({"prompt": "Hello"})


@pytest.mark.security
def test_direct_mcp_calls_cannot_turn_off_write_approval():
    binding = ActionBinding(type="mcp.call", direct=True)
    call = {"connection_id": str(uuid4()), "tool": "echo", "arguments": {"text": "hello"}}
    config, _ = binding.resolve_call(call)
    assert config is not None and config.model_dump()["approval"] == "writes"
    with pytest.raises(ValueError, match="require approval"):
        binding.resolve_call({**call, "approval": "none"})
    with pytest.raises(ValidationError, match="generated by the server"):
        PythonActionsConfig.model_validate(
            {"code": "args", "actions": {"direct": {"type": "mcp.call", "direct": True}}}
        )


@pytest.mark.security
async def test_publish_checks_each_bound_table_as_the_author(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession
):
    table = TableIORef(table_id=uuid4(), schema_version=1)
    graph = _script(
        {"case": {"type": "table.record.get", "config": {"table": table.model_dump(mode="json")}}}
    )
    lookup = AsyncMock(return_value=None)
    monkeypatch.setattr(virtual_table_repo, "get_table", lookup)
    ctx = _ctx()
    with pytest.raises(GraphValidationError) as refused:
        await validate_graph(mock_db_session, ctx, graph)
    assert {
        "field": f"nodes.{graph.entry_node_id}.config.actions.case.config.table",
        "message": "This table does not exist or is not accessible",
    } in refused.value.details["fields"]
    lookup.assert_awaited_once_with(
        mock_db_session, table.table_id, organization_id=ctx.organization_id
    )


async def test_publish_refuses_a_bound_answer_format_the_validator_cannot_check(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession
):
    monkeypatch.setattr(_model_step, "problems", AsyncMock(return_value=[]))
    schema = {"type": "object", "properties": {"code": {"type": "string", "pattern": "(a)\\1"}}}
    config = PythonActionsConfig.model_validate(
        {
            "code": "args",
            "actions": {
                "link": {"type": "flow.resume_link"},
                "score": {
                    "type": "ai.prompt",
                    "config": {
                        "model_profile_id": str(uuid4()),
                        "structured_output_schema": schema,
                    },
                },
            },
        }
    )

    problems = await action_resource_problems(mock_db_session, _ctx(), config)

    assert [field for field, _ in problems] == ["actions.score.config.structured_output_schema"]
    assert "linear time" in problems[0][1]


@pytest.mark.security
async def test_binding_does_not_grant_a_missing_deployment_scope(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession
):
    monkeypatch.setattr(agent_registry, "DEFAULT_GRANTED_SCOPES", frozenset())
    graph = _script({"subscript": {"type": "code.python.simple", "config": {"code": "print(1)"}}})
    with pytest.raises(GraphValidationError) as refused:
        await validate_graph(mock_db_session, _ctx(), graph)
    assert {
        "field": f"nodes.{graph.entry_node_id}.config.actions.subscript",
        "message": "This deployment has not granted: code:execute",
    } in refused.value.details["fields"]


@pytest.mark.security
@pytest.mark.parametrize("field", ["code", "actions", "actions.lookup"])
async def test_runtime_data_cannot_replace_the_reviewed_program_or_bindings(
    field: str, mock_db_session: AsyncSession
):
    graph = _script({})
    binding = Binding(
        target_node_id=graph.entry_node_id,
        target_field=field,
        source=LiteralValue(value="print(1)"),
    )
    with pytest.raises(GraphValidationError) as refused:
        await validate_graph(
            mock_db_session, _ctx(), graph.model_copy(update={"bindings": (binding,)})
        )
    assert any(
        "fixed in the workflow version" in error["message"]
        for error in refused.value.details["fields"]
    )


def test_bound_actions_count_toward_the_publish_work_limit(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "WORKFLOW_GRAPH_MAX_NODES", 1)
    assert graph_size_problems(_script({"echo": {"type": "debug.echo"}}))


def test_export_removes_nested_resource_pins_and_table_dependencies_still_count():
    table = TableIORef(table_id=uuid4(), schema_version=1, column_ids=(uuid4(),))
    mailbox = str(uuid4())
    graph = _script(
        {
            "lookup": {
                "type": "table.record.get",
                "config": {"table": table.model_dump(mode="json")},
            },
            "reply": {
                "type": "flow.await_reply",
                "config": {"provider": "google", "connection_id": mailbox},
            },
        }
    )
    assert _table_references(graph.model_dump(mode="json")) == [(table.table_id, table.column_ids)]
    carried, missing = portable(graph)
    assert str(table.table_id) not in carried.model_dump_json()
    assert mailbox not in carried.model_dump_json()
    assert [(m.field, m.kind) for m in missing] == [
        ("actions.lookup.config.table", "table"),
        ("actions.reply.config.connection_id", "mcp_connection"),
    ]
    assert carried.nodes[0].config["actions"]["lookup"]["type"] == "table.record.get"


@pytest.mark.parametrize(
    "actions",
    [
        123,
        {"f": []},
        {"f": {"type": "debug.echo", "version": False}},
        {"f": {"type": "unknown"}},
        {"f": {"type": PYTHON_ACTIONS}},
    ],
)
def test_export_does_not_guess_how_to_strip_an_unrecognized_action(actions: object):
    with pytest.raises(GraphValidationError):
        portable(_script(actions))


def test_a_stale_or_mismatched_wait_cannot_receive_a_callback():
    graph = _script(
        {
            "external": {"type": "flow.wait", "config": {"until_called": True}},
            "timer": {"type": "flow.wait", "config": {"seconds": 5}},
        }
    )
    child = NodeRun(
        node_instance_id=graph.entry_node_id, scope_path=[{"action": "missing", "index": 0}]
    )
    assert configured_step(graph.node_by_id, child) is None
    assert configured_step({}, child) is None
    child.scope_path = [{"action": "timer", "index": 0}]
    assert configured_step(graph.node_by_id, child) == ("flow.wait", {"seconds": 5})


def test_each_page_may_override_the_offset_but_not_the_bound_table_or_limit():
    table = TableIORef(table_id=uuid4(), schema_version=1)
    query = ActionBinding(
        type="table.record.query", config={"table": table.model_dump(mode="json"), "limit": 10}
    )
    first, _ = query.resolve_call({})
    next_page, data = query.resolve_call({"skip": 10})
    assert next_page is not None and first is not None and data is None
    assert first.model_dump()["skip"] == 0
    assert next_page.model_dump() == {**first.model_dump(), "skip": 10}
    with pytest.raises(ValidationError):
        query.resolve_call({"skip": -1})
    for name in ("table", "limit", "unknown"):
        with pytest.raises(ValueError, match="no callable data field"):
            query.resolve_call({name: 1})


def test_http_url_and_body_are_validated_by_their_own_schemas():
    request = ActionBinding(
        type="http.request", config={"method": "POST", "url": "https://example.org"}
    )
    config, data = request.resolve_call({"url": "https://example.org/api", "body": {"count": 2}})
    assert config is not None and config.model_dump()["url"] == "https://example.org/api"
    assert data is not None and data.model_dump() == {"body": {"count": 2}}
    for field in ("auth", "headers", "method", "idempotency_key_header", "timeout_seconds"):
        with pytest.raises(ValueError, match="no callable data field"):
            request.resolve_call({field: "ignored"})


def test_script_inputs_win_over_config_defaults_and_required_fields_are_still_required():
    echo = ActionBinding(type="debug.echo", config={"message": "default"})
    config, data = echo.resolve_call({"message": "override"})
    assert config is not None and config.model_dump()["message"] == "default"
    assert data is not None and data.model_dump()["message"] == "override"
    assert echo.resolve_call({})[1] is None
    file = ActionBinding(type="convert.text_to_file")
    with pytest.raises(ValidationError):
        file.resolve_call({"filename": "ticket.txt"})
    config, data = file.resolve_call({"filename": "ticket.txt", "text": "case"})
    assert config is not None and config.model_dump()["filename"] == "ticket.txt"
    assert data is not None and data.model_dump()["text"] == "case"


@pytest.mark.parametrize("action_type", ["http.request", "http.upload", "http.download"])
def test_a_script_can_supply_the_required_http_url_at_call_time(action_type: str):
    binding = ActionBinding(type=action_type)
    call_inputs = (
        {
            "file": {
                "kind": "file",
                "file_id": str(uuid4()),
                "content_type": "text/plain",
                "byte_size": 10,
            }
        }
        if action_type == "http.upload"
        else {}
    )
    with pytest.raises(ValidationError, match="url"):
        binding.resolve_call(call_inputs)
    config, _ = binding.resolve_call({**call_inputs, "url": "https://example.org/report"})
    assert config is not None and config.model_dump()["url"] == "https://example.org/report"
    for bad in ("", None):
        with pytest.raises(ValidationError, match="url"):
            ActionBinding(type=action_type, config={"url": bad})
    with pytest.raises(ValidationError, match="timeout_seconds"):
        ActionBinding(type=action_type, config={"timeout_seconds": -1})


@pytest.mark.security
async def test_an_omitted_http_url_does_not_hide_a_vault_reference_from_publish(
    monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncSession
):
    from app.repositories import organization_secret as secret_repo

    secret_id = uuid4()
    lookup = AsyncMock(return_value=None)
    monkeypatch.setattr(secret_repo, "get", lookup)
    graph = _script(
        {
            "fetch": {
                "type": "http.request",
                "config": {"auth": {"kind": "bearer", "secret_id": str(secret_id)}},
            }
        }
    )
    ctx = _ctx()
    with pytest.raises(GraphValidationError) as refused:
        await validate_graph(mock_db_session, ctx, graph)
    assert any(
        error["field"].endswith("actions.fetch.config.auth.secret_id")
        for error in refused.value.details["fields"]
    )
    lookup.assert_awaited_once_with(mock_db_session, secret_id, organization_id=ctx.organization_id)


@pytest.mark.security
async def test_a_computed_table_name_does_not_hide_create_permission_or_fixed_columns(
    mock_db_session: AsyncSession,
):
    columns = [{"label": "Title", "type": "text"}]
    graph = _script({"create": {"type": "table.create", "config": {"columns": columns}}})
    viewer = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="viewer",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    with pytest.raises(GraphValidationError) as refused:
        await validate_graph(mock_db_session, viewer, graph)
    assert any(
        error["message"] == "You cannot create tables" for error in refused.value.details["fields"]
    )
    with pytest.raises(ValidationError, match="columns"):
        ActionBinding(type="table.create")
    with pytest.raises(ValidationError, match="Only a GET fetches pages"):
        ActionBinding(
            type="http.request",
            config={
                "method": "POST",
                "pagination": {"mode": "page", "items_path": "items", "param": "page"},
            },
        )
