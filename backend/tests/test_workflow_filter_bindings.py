"""An existing table filter can take its operand from an earlier step."""

from copy import deepcopy
from uuid import uuid4

import pytest

from app.services.workflow_execution.dispatcher import _resolve_io
from app.services.workflow_execution.exceptions import InvalidBindingError
from app.workflows import _registry
from app.workflows.contracts.io import Binding, LiteralValue, NodeOutputRef
from app.workflows.graph import validate
from app.workflows.graph.model import NodeInstance, NodePosition, WorkflowGraph


def _graph(
    definition_id: str = "table.record.query", field: str = "filters/0/value"
) -> WorkflowGraph:
    entry = NodeInstance(
        id=uuid4(),
        definition_id="trigger.manual",
        definition_version=1,
        layout=NodePosition(x=0, y=0),
    )
    node = NodeInstance(
        id=uuid4(),
        definition_id=definition_id,
        definition_version=1,
        layout=NodePosition(x=100, y=0),
        config={
            "table": {"table_id": str(uuid4()), "schema_version": 1},
            "filters": [
                {"column_id": str(uuid4()), "op": "eq"},
                {"column_id": str(uuid4()), "op": "gte", "value": 10},
                {"column_id": str(uuid4()), "op": "is_null", "value": True},
            ],
        },
    )
    return WorkflowGraph(
        entry_node_id=entry.id,
        nodes=(entry, node),
        bindings=(
            Binding(
                target_node_id=node.id,
                target_field=field,
                source=NodeOutputRef(
                    node_id=entry.id, port="out", field_path=("payload", "thread_id")
                ),
            ),
        ),
    )


@pytest.mark.parametrize("kind", ["table.record.query", "table.record.exists"])
def test_resolving_two_values_preserves_other_filters_and_the_saved_config(kind: str) -> None:
    graph = _graph(kind)
    entry, target = graph.nodes
    saved = deepcopy(target.config)
    definition = _registry.get(kind, 1)
    extra = Binding(
        target_node_id=target.id, target_field="filters/2/value", source=LiteralValue(value=False)
    )
    graph = graph.model_copy(update={"bindings": (*graph.bindings, extra)})
    definitions = {target.id: definition}
    assert not validate._binding_target_field_problems(graph, definitions)
    assert not validate._literal_binding_type_problems(graph, definitions)
    assert not validate._rule_9_required_inputs_bound(graph, definitions)
    for thread in ("first", "second"):
        config, _ = _resolve_io(
            graph,
            target,
            definition,
            outputs={
                entry.id: {"status": "completed", "output": {"payload": {"thread_id": thread}}}
            },
        )
        assert config is not None
        rows = config.model_dump(mode="json")["filters"]
        assert rows == [
            {**saved["filters"][0], "value": thread},
            saved["filters"][1],
            {**saved["filters"][2], "value": False},
        ]
        assert target.config == saved


@pytest.mark.parametrize(
    "field",
    [
        "filters/0/column_id",
        "filters/00/value",
        "filters/-1/value",
        "filters/0/op",
        "filters/3/value",
        "filters/99/value",
        "filters/0/value/key",
    ],
)
def test_only_canonical_operands_on_existing_rows_are_allowed(field: str) -> None:
    graph = _graph(field=field)
    node = graph.nodes[1]
    assert validate._binding_target_field_problems(
        graph, {node.id: _registry.get(node.definition_id, 1)}
    )


def test_only_enabled_record_reads_need_an_existing_filter_row() -> None:
    graph = _graph()
    trigger, query = graph.nodes
    parked = query.model_copy(update={"id": uuid4(), "config": {}, "disabled": True})
    stale = graph.bindings[0].model_copy(update={"target_node_id": parked.id})
    graph = graph.model_copy(
        update={"nodes": (trigger, parked, query), "bindings": (stale, *graph.bindings)}
    )
    definition = _registry.get(query.definition_id, 1)
    definitions = {query.id: definition, parked.id: definition}
    assert not validate._binding_target_field_problems(graph, definitions)
    restored = parked.model_copy(update={"disabled": False})
    active = graph.model_copy(update={"nodes": (trigger, restored, query)})
    assert validate._binding_target_field_problems(active, definitions) == [
        ("bindings.0", "Bind the value of an existing filter row")
    ]


def test_missing_source_and_missing_row_cannot_drop_a_filter() -> None:
    graph = _graph()
    node = graph.nodes[1]
    definition = _registry.get(node.definition_id, 1)
    with pytest.raises(InvalidBindingError):
        _resolve_io(graph, node, definition, outputs={})
    node.config.pop("filters")
    assert validate._binding_target_field_problems(graph, {node.id: definition})
    with pytest.raises(InvalidBindingError):
        _resolve_io(
            graph,
            node,
            definition,
            outputs={
                graph.entry_node_id: {
                    "status": "completed",
                    "output": {"payload": {"thread_id": "first"}},
                }
            },
        )


def test_the_whole_list_and_a_row_cannot_compete() -> None:
    graph = _graph()
    node = graph.nodes[1]
    entire = Binding(target_node_id=node.id, target_field="filters", source=LiteralValue(value=[]))
    graph = graph.model_copy(update={"bindings": (*graph.bindings, entire)})
    definitions = {node.id: _registry.get(node.definition_id, 1)}
    assert not validate._binding_target_field_problems(graph, definitions)
    assert validate._rule_9_required_inputs_bound(graph, definitions)


def test_filter_expression_uses_the_selected_output_and_reports_invalid_data() -> None:
    graph = _graph()
    entry, target = graph.nodes
    definition = _registry.get(target.definition_id, 1)
    source = NodeOutputRef(
        node_id=entry.id,
        port="out",
        field_path=("payload",),
        expression="records[0].fields.number + 1",
    )
    binding = graph.bindings[0].model_copy(update={"source": source})
    graph = graph.model_copy(update={"bindings": (binding,)})
    config, _ = _resolve_io(
        graph,
        target,
        definition,
        outputs={
            entry.id: {
                "status": "completed",
                "output": {"payload": {"records": [{"fields": {"number": 4}}]}},
            }
        },
    )
    assert config is not None
    assert config.model_dump()["filters"][0]["value"] == 5
    with pytest.raises(InvalidBindingError) as caught:
        _resolve_io(
            graph,
            target,
            definition,
            outputs={entry.id: {"status": "completed", "output": {"payload": {"records": []}}}},
        )
    assert caught.value.details["field"] == "filters/0/value"
