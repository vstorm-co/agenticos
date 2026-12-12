"""The graph a step test runs: the step, what it depends on, and their known data.

Testing one step should not mean running the whole workflow again. The step
keeps only what leads to it - its ancestors along the edges, and the whole body
of any loop among them - and every ancestor with data already known (from the
author's pin or from an earlier test run) hands that data on instead of running.
By default what the step leads to is left out, so nothing after it runs. A test
that goes onward keeps those steps too, and they run: it continues a run from the
step, handing on what the steps before it output.
"""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from app.workflows import _registry
from app.workflows.graph.errors import StepNotTestableError
from app.workflows.graph.model import WorkflowGraph
from app.workflows.graph.validate import node_scope_map


def step_subgraph(
    graph: WorkflowGraph,
    node_id: UUID,
    known_outputs: Mapping[UUID, dict[str, Any]],
    *,
    onward: bool = False,
) -> tuple[WorkflowGraph, frozenset[UUID]]:
    """The part of a validated `graph` a test of `node_id` runs, and the steps that
    were handed known data.

    The step itself always runs: its own pin is dropped. With `onward` the steps
    after it run too, each with its own pin, and so does the whole body of any
    loop among them; the steps they read from that come before the step hand on
    `known_outputs`. An ancestor's own pin wins over `known_outputs`, and a control
    step (a branch, a loop) or a step set aside always runs, since what a control
    step decides is the route rather than data to hand on. The second value holds
    the steps whose pin came from `known_outputs`.

    Raises:
        StepNotTestableError: `graph` has no step `node_id`, or the step sits
            inside a loop's body.
    """
    if node_id not in graph.node_by_id:
        raise StepNotTestableError(
            node_id=node_id, reason="unknown_step", message="This workflow has no such step"
        )
    if node_id in node_scope_map(graph):
        raise StepNotTestableError(
            node_id=node_id,
            reason="inside_a_loop",
            message="A step inside a loop runs once per item; test the loop instead",
        )

    start = _with_descendants(graph, node_id) if onward else {node_id}
    kept = _with_ancestors(graph, start)
    nodes = []
    reused: set[UUID] = set()
    for node in graph.nodes:
        if node.id not in kept:
            continue
        if node.id == node_id:
            nodes.append(node.model_copy(update={"pinned_output": None, "pin_digest": None}))
            continue
        known = known_outputs.get(node.id)
        is_control = _registry.get(node.definition_id, node.definition_version).kind == "control"
        if (
            node.id not in start
            and node.pinned_output is None
            and known is not None
            and not is_control
            and not node.disabled
        ):
            node = node.model_copy(update={"pinned_output": known})
            reused.add(node.id)
        nodes.append(node)
    narrowed = graph.model_copy(
        update={
            "nodes": tuple(nodes),
            "edges": tuple(
                edge
                for edge in graph.edges
                if edge.source_node_id in kept and edge.target_node_id in kept
            ),
            "bindings": tuple(
                binding for binding in graph.bindings if binding.target_node_id in kept
            ),
            "scopes": tuple(scope for scope in graph.scopes if scope.scope_node_id in kept),
            "notes": (),
        }
    )
    return narrowed, frozenset(reused)


def _with_descendants(graph: WorkflowGraph, node_id: UUID) -> set[UUID]:
    """`node_id`, everything an edge path leads to from it, and every such loop's whole body."""
    successors: dict[UUID, set[UUID]] = {}
    for edge in graph.edges:
        successors.setdefault(edge.source_node_id, set()).add(edge.target_node_id)
    bodies = {scope.scope_node_id: scope.body_node_ids for scope in graph.scopes}
    reached: set[UUID] = set()
    pending = [node_id]
    while pending:
        current = pending.pop()
        if current in reached:
            continue
        reached.add(current)
        pending.extend(successors.get(current, ()))
        pending.extend(bodies.get(current, ()))
    return reached


def _with_ancestors(graph: WorkflowGraph, start: set[UUID]) -> set[UUID]:
    """`start`, everything with an edge path into it, and every kept loop's whole body."""
    predecessors: dict[UUID, set[UUID]] = {}
    for edge in graph.edges:
        predecessors.setdefault(edge.target_node_id, set()).add(edge.source_node_id)
    bodies = {scope.scope_node_id: scope.body_node_ids for scope in graph.scopes}
    kept: set[UUID] = set()
    pending = list(start)
    while pending:
        current = pending.pop()
        if current in kept:
            continue
        kept.add(current)
        pending.extend(predecessors.get(current, ()))
        pending.extend(bodies.get(current, ()))
    return kept
