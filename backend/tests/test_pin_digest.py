"""The digest of a step's settings stored beside its pinned data, and every place
that drops the pin dropping the digest with it."""

import uuid
from itertools import pairwise
from typing import Any

from app.services.workflow_registry import _without_pins
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph
from app.workflows.graph.portable import portable
from app.workflows.graph.step import step_subgraph


def _node(definition_id: str, **extra: Any) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        config={},
        layout=NodePosition(x=0, y=0),
        **extra,
    )


def _graph(*nodes: NodeInstance) -> WorkflowGraph:
    edges = tuple(
        Edge(
            id=uuid.uuid4(),
            source_node_id=a.id,
            source_port="out",
            target_node_id=b.id,
            target_port="in",
        )
        for a, b in pairwise(nodes)
    )
    return WorkflowGraph(entry_node_id=nodes[0].id, nodes=nodes, edges=edges)


def test_a_node_stores_the_digest_beside_its_pin():
    node = _node("debug.echo", pinned_output={"a": 1}, pin_digest="1f2e3d4c")
    restored = NodeInstance.model_validate(node.model_dump(mode="json"))
    assert restored.pin_digest == "1f2e3d4c"


def test_a_stored_node_without_the_digest_loads_with_none():
    assert _node("debug.echo", pinned_output={"a": 1}).pin_digest is None


def test_publishing_drops_the_digest_with_the_pin():
    node = _node("debug.echo", pinned_output={"a": 1}, pin_digest="1f2e3d4c")
    frozen = _without_pins(_graph(node)).nodes[0]
    assert frozen.pinned_output is None
    assert frozen.pin_digest is None


def test_the_portable_export_drops_the_digest_with_the_pin():
    node = _node("debug.echo", pinned_output={"a": 1}, pin_digest="1f2e3d4c")
    carried, _ = portable(_graph(node))
    assert carried.nodes[0].pin_digest is None


def test_testing_a_step_drops_its_own_pin_and_digest_and_leaves_known_pins_without_one():
    entry = _node("trigger.manual")
    middle = _node("debug.echo", pinned_output={"a": 1}, pin_digest="1f2e3d4c")
    last = _node("debug.echo")
    graph = _graph(entry, middle, last)
    narrowed, reused = step_subgraph(graph, middle.id, {entry.id: {"x": 1}})
    by_id = {node.id: node for node in narrowed.nodes}
    assert by_id[middle.id].pinned_output is None
    assert by_id[middle.id].pin_digest is None
    assert by_id[entry.id].pinned_output == {"x": 1}
    assert by_id[entry.id].pin_digest is None
    assert reused == {entry.id}
