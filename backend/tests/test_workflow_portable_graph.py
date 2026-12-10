"""What a portable graph leaves out: every pinned resource, pinned data, and
table or file references - and the step kinds it cannot carry at all."""

import uuid
from typing import Any

import pytest

from app.workflows.contracts.io import Binding, FileRef, LiteralValue, TableIORef
from app.workflows.graph.errors import GraphValidationError
from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph
from app.workflows.graph.portable import portable


def _node(definition_id: str, config: dict[str, Any], **extra: Any) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        config=config,
        layout=NodePosition(x=0, y=0),
        **extra,
    )


def test_a_step_following_the_live_agent_version_leaves_the_portable_export_as_a_pin_does():
    live = _node("agent.run", {"agent": {"agent_id": str(uuid.uuid4()), "follow_live": True}})
    graph = WorkflowGraph(entry_node_id=live.id, nodes=(live,))

    carried, unresolved = portable(graph)

    assert carried.nodes[0].config == {}
    assert [(item.field, item.kind) for item in unresolved] == [("agent", "agent")]


def test_every_pinned_resource_is_taken_out_and_named():
    secret = str(uuid.uuid4())
    agent = _node(
        "agent.run",
        {
            "agent": {"agent_id": str(uuid.uuid4()), "version_id": str(uuid.uuid4())},
            "structured_output_schema": {"type": "object"},
        },
        pinned_output={"text": "a real answer"},
    )
    http = _node(
        "http.request",
        {
            "url": "https://api.example.com",
            "headers": {"Accept": "application/json"},
            "auth": {"kind": "bearer", "secret_id": secret},
        },
    )
    notify = _node(
        "notification.send",
        {"recipients": [str(uuid.uuid4())], "subject": "Hi", "channels": ["in_app"]},
        label="Tell the team",
    )
    mapping = {"target_field": "email", "source_path": "source.email", "coerce_to": "string"}
    mapped = _node("data.map", {"mappings": [mapping]})
    trigger = _node("trigger.manual", {})
    output = _node("core.output", {})
    graph = WorkflowGraph(
        entry_node_id=trigger.id, nodes=(trigger, agent, http, notify, mapped, output)
    )

    carried, unresolved = portable(graph)

    by_id = {node.id: node for node in carried.nodes}
    assert by_id[agent.id].config == {"structured_output_schema": {"type": "object"}}
    assert by_id[agent.id].pinned_output is None
    assert by_id[mapped.id].config == {"mappings": [mapping]}
    assert by_id[notify.id].config == {"subject": "Hi", "channels": ["in_app"]}
    assert by_id[http.id].config == {
        "url": "https://api.example.com",
        "headers": {"Accept": "application/json"},
        "auth": {"kind": "bearer"},
    }
    assert {(item.node_id, item.step, item.field, item.kind) for item in unresolved} == {
        (agent.id, "Run an agent", "agent", "agent"),
        (http.id, "HTTP request", "auth.secret_id", "secret"),
        (notify.id, "Tell the team", "recipients", "member"),
    }
    assert secret not in carried.model_dump_json()


def test_a_binding_to_a_table_or_a_file_is_taken_out():
    step = _node("debug.echo", {"message": "hi"})
    table = TableIORef(table_id=uuid.uuid4(), schema_version=1)
    graph = WorkflowGraph(
        entry_node_id=step.id,
        nodes=(step,),
        bindings=(
            Binding(target_node_id=step.id, target_field="a", source=table),
            Binding(
                target_node_id=step.id,
                target_field="b",
                source=FileRef(file_id=uuid.uuid4(), content_type="text/plain", byte_size=1),
            ),
            Binding(target_node_id=step.id, target_field="c", source=LiteralValue(value=1)),
        ),
    )

    carried, unresolved = portable(graph)

    assert [binding.target_field for binding in carried.bindings] == ["c"]
    assert {(item.step, item.field, item.kind) for item in unresolved} == {
        ("Echo", "a", "table"),
        ("Echo", "b", "file"),
    }


def test_a_step_this_deployment_does_not_have_is_named():
    unknown = _node("future.step", {})
    with pytest.raises(GraphValidationError) as refused:
        portable(WorkflowGraph(entry_node_id=unknown.id, nodes=(unknown,)))
    assert f"nodes.{unknown.id}" in str(refused.value.details)


def test_an_agent_configured_in_a_step_travels_without_this_deployments_ids():
    """Its instructions and capabilities are the point of exporting it; its model,
    knowledge, servers, delegates and a capability's secret are this deployment's."""
    spec = {
        "name": "Lead scorer",
        "instructions": "Score the lead.",
        "model_profile_id": str(uuid.uuid4()),
        "collection_ids": [str(uuid.uuid4())],
        "capabilities": [
            {"id": "web_research", "config": {"secret_id": str(uuid.uuid4()), "max_results": 3}},
            {"id": "clock"},
        ],
        "mcp_servers": [{"connection_id": str(uuid.uuid4())}],
    }
    step = _node("agent.run", {"inline": spec, "max_cost_usd": 0.5})

    graph, unresolved = portable(
        WorkflowGraph(entry_node_id=step.id, nodes=(step,), edges=(), bindings=())
    )

    kept = graph.nodes[0].config
    assert kept["max_cost_usd"] == 0.5
    assert kept["inline"] == {
        "name": "Lead scorer",
        "instructions": "Score the lead.",
        "capabilities": [
            {"id": "web_research", "config": {"max_results": 3}},
            {"id": "clock"},
        ],
        "mcp_servers": [],
    }
    assert sorted(entry.field for entry in unresolved) == [
        "inline.capabilities.0.config.secret_id",
        "inline.collection_ids",
        "inline.mcp_servers.0",
        "inline.model_profile_id",
    ]
    assert {entry.kind for entry in unresolved} == {"agent_spec"}


def test_inline_agent_application_data_that_looks_like_a_uuid_survives_export():
    identifier = str(uuid.uuid4())
    variable = {"name": "tenant_id", "value": identifier}
    schema = {"type": "object", "properties": {"id": {"const": identifier}}}
    step = _node(
        "agent.run",
        {"inline": {"name": "Example", "variables": [variable], "output_schema": schema}},
    )
    carried, unresolved = portable(WorkflowGraph(entry_node_id=step.id, nodes=(step,)))
    assert carried.nodes[0].config["inline"] == {
        "name": "Example",
        "variables": [variable],
        "output_schema": schema,
    }
    assert not unresolved


def test_an_unset_model_and_a_capability_without_settings_stay_portable() -> None:
    spec = {"name": "Example", "model_profile_id": None, "capabilities": [{"id": "charts"}]}
    step = _node("agent.run", {"inline": spec})
    carried, unresolved = portable(WorkflowGraph(entry_node_id=step.id, nodes=(step,)))
    assert carried.nodes[0].config["inline"] == spec
    assert not unresolved


def test_schema_declared_reference_list_items_are_omitted_individually() -> None:
    from app.workflows.graph.portable import _strip_spec

    identity = str(uuid.uuid4())
    found: list[tuple[str, str]] = []
    carried = _strip_spec(
        [identity, None],
        {"type": "array", "items": {"type": "string", "format": "uuid"}},
        {},
        "inline.resource_ids",
        found,
    )
    assert carried == [None]
    assert found == [("inline.resource_ids.0", "agent_spec")]
