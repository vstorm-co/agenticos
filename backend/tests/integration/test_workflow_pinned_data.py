"""Pinned data and a single step's test: what a test run hands on without running a step."""

import uuid
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.db.models.workflow_run import NodeRunStatus, WorkflowRunMode, WorkflowRunStatus
from app.repositories import workflow_run as workflow_run_repo
from app.schemas.workflow_run import WorkflowRunStart, WorkflowStepTest
from app.workflows.contracts.io import Binding, NodeOutputRef
from app.workflows.graph.errors import StepNotTestableError
from app.workflows.graph.model import (
    MAX_PINNED_BYTES,
    Edge,
    NodeInstance,
    NodePosition,
    WorkflowGraph,
)
from app.workflows.graph.step import step_subgraph
from app.workflows.graph.validate import derive_scopes, validate_graph
from app.workflows.triggers import entry_graph
from tests.integration.workflow_run_support import drive, node_statuses, seed_run

pytestmark = pytest.mark.anyio

MAPPING = {
    "mappings": [{"target_field": "label", "source_path": "'mapped'", "coerce_to": "string"}]
}
PINNED = {"values": {"label": "pinned"}}


def _node(definition_id: str, config: dict[str, Any] | None = None, **extra: Any) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        config=config or {},
        layout=NodePosition(x=0, y=0),
        **extra,
    )


def _edge(source: NodeInstance, target: NodeInstance, port: str = "out") -> Edge:
    return Edge(
        id=uuid.uuid4(),
        source_node_id=source.id,
        source_port=port,
        target_node_id=target.id,
        target_port="in",
    )


def _bind(target: NodeInstance, field: str, source: NodeInstance, *path: str) -> Binding:
    return Binding(
        target_node_id=target.id,
        target_field=field,
        source=NodeOutputRef(node_id=source.id, port="out", field_path=tuple(path)),
    )


class _Line:
    """input -> map -> output, the output reading what the map made."""

    def __init__(self, **map_extra: Any) -> None:
        self.entry = _node("core.input")
        self.map = _node("data.map", MAPPING, **map_extra)
        self.out = _node("core.output")
        self.graph = WorkflowGraph(
            entry_node_id=self.entry.id,
            nodes=(self.entry, self.map, self.out),
            edges=(_edge(self.entry, self.map), _edge(self.map, self.out)),
            bindings=(
                _bind(self.map, "source", self.entry, "payload"),
                _bind(self.out, "text", self.map, "values", "label"),
            ),
        )


class TestPinnedData:
    async def test_a_test_run_hands_on_the_pinned_data_instead_of_running_the_step(
        self, engine: AsyncEngine
    ):
        line = _Line(pinned_output=PINNED)
        seeded = await seed_run(engine, line.graph)

        run = await drive(seeded)

        assert run.status == WorkflowRunStatus.SUCCEEDED.value
        assert run.output["text"] == "pinned"

    async def test_a_pinned_output_step_still_names_the_runs_answer(self, engine: AsyncEngine):
        pinned = {"text": "pinned answer", "sources": [], "artifacts": [], "structured": None}
        entry, out = _node("core.input"), _node("core.output", pinned_output=pinned)
        graph = WorkflowGraph(
            entry_node_id=entry.id, nodes=(entry, out), edges=(_edge(entry, out),)
        )

        run = await drive(await seed_run(engine, graph))

        assert run.status == WorkflowRunStatus.SUCCEEDED.value
        assert run.output == pinned

    async def test_a_pinned_respond_step_still_answers_the_webhook(self, engine: AsyncEngine):
        pinned = {"status_code": 201, "headers": {}, "body": "pinned body"}
        entry, respond = _node("core.input"), _node("webhook.respond", pinned_output=pinned)
        graph = WorkflowGraph(
            entry_node_id=entry.id, nodes=(entry, respond), edges=(_edge(entry, respond),)
        )

        run = await drive(await seed_run(engine, graph))

        assert run.status == WorkflowRunStatus.SUCCEEDED.value
        assert run.webhook_response == pinned

    async def test_a_real_run_runs_the_step_whatever_is_pinned(self, engine: AsyncEngine):
        line = _Line(pinned_output=PINNED)
        seeded = await seed_run(engine, line.graph)
        async with seeded.factory() as db:
            await workflow_run_repo.update_run(
                db, run=seeded.run, update_data={"mode": WorkflowRunMode.REAL.value}
            )
            await db.commit()

        run = await drive(seeded)

        assert run.output["text"] == "mapped"

    async def test_a_deciding_step_decides_whatever_is_pinned(self, engine: AsyncEngine):
        entry = _node("core.input")
        decide = _node(
            "logic.if", {"condition": "value.name == 'Ada'"}, pinned_output={"nothing": True}
        )
        out = _node("core.output")
        graph = WorkflowGraph(
            entry_node_id=entry.id,
            nodes=(entry, decide, out),
            edges=(_edge(entry, decide), _edge(decide, out, "true")),
            bindings=(
                _bind(decide, "value", entry, "payload"),
                _bind(out, "text", entry, "payload", "name"),
            ),
        )
        seeded = await seed_run(engine, graph, run_input={"name": "Ada"})

        run = await drive(seeded)

        assert (run.status, run.output["text"]) == (WorkflowRunStatus.SUCCEEDED.value, "Ada")

    def test_pinned_data_has_a_size_limit(self):
        with pytest.raises(ValidationError, match="Pinned data may take at most"):
            _node("data.map", MAPPING, pinned_output={"text": "x" * MAX_PINNED_BYTES})


class TestTheStepsGraph:
    def test_it_keeps_the_step_and_what_leads_to_it_and_pins_what_is_known(self):
        line = _Line()
        known = {line.entry.id: {"payload": {"name": "Ada"}}}

        graph, _ = step_subgraph(line.graph, line.map.id, known)

        assert [node.id for node in graph.nodes] == [line.entry.id, line.map.id]
        assert graph.node_by_id[line.entry.id].pinned_output == known[line.entry.id]
        assert [edge.target_node_id for edge in graph.edges] == [line.map.id]
        assert [binding.target_node_id for binding in graph.bindings] == [line.map.id]

    def test_the_step_itself_runs_and_an_authors_pin_wins_over_the_last_run(self):
        entry = _node("core.input", pinned_output={"payload": {"name": "Pinned"}})
        middle = _node("data.map", MAPPING, pinned_output=PINNED)
        graph = WorkflowGraph(
            entry_node_id=entry.id, nodes=(entry, middle), edges=(_edge(entry, middle),)
        )

        narrowed, _ = step_subgraph(graph, middle.id, {entry.id: {"payload": {"name": "Last"}}})

        assert narrowed.node_by_id[entry.id].pinned_output == {"payload": {"name": "Pinned"}}
        assert narrowed.node_by_id[middle.id].pinned_output is None

    def test_a_loop_before_the_step_comes_whole_and_runs(self):
        entry, loop, item = _node("core.input"), _node("control.foreach"), _node("loop.item")
        item = item.model_copy(update={"scope_id": loop.id})
        out = _node("core.output")
        graph = derive_scopes(
            WorkflowGraph(
                entry_node_id=entry.id,
                nodes=(entry, loop, item, out),
                edges=(_edge(entry, loop), _edge(loop, out, "done")),
            )
        )

        narrowed, _ = step_subgraph(graph, out.id, {loop.id: {"done": []}})

        assert {node.id for node in narrowed.nodes} == {entry.id, loop.id, item.id, out.id}
        assert narrowed.node_by_id[loop.id].pinned_output is None
        assert [scope.scope_node_id for scope in narrowed.scopes] == [loop.id]

        with pytest.raises(StepNotTestableError) as refused:
            step_subgraph(graph, item.id, {})
        assert refused.value.details["reason"] == "inside_a_loop"

    def test_a_step_reached_two_ways_keeps_each_ancestor_once(self):
        entry = _node("core.input")
        left, right = _node("data.map", MAPPING), _node("data.map", MAPPING)
        out = _node("core.output")
        graph = WorkflowGraph(
            entry_node_id=entry.id,
            nodes=(entry, left, right, out),
            edges=(_edge(entry, left), _edge(entry, right), _edge(left, out), _edge(right, out)),
        )

        narrowed, _ = step_subgraph(graph, out.id, {})

        assert [node.id for node in narrowed.nodes] == [entry.id, left.id, right.id, out.id]
        assert len(narrowed.edges) == 4

    def test_a_step_the_draft_does_not_have_is_refused(self):
        with pytest.raises(StepNotTestableError) as refused:
            step_subgraph(_Line().graph, uuid.uuid4(), {})

        assert refused.value.details["reason"] == "unknown_step"

    async def test_testing_a_step_runs_it_on_the_known_data_and_nothing_after_it(
        self, engine: AsyncEngine
    ):
        line = _Line()
        graph, _ = step_subgraph(line.graph, line.map.id, {line.entry.id: {"payload": {}}})
        seeded = await seed_run(engine, graph)
        async with async_sessionmaker(engine)() as db:
            await validate_graph(db, seeded.ctx, line.graph)

        run = await drive(seeded)

        assert run.status == WorkflowRunStatus.SUCCEEDED.value
        statuses = await node_statuses(seeded)
        assert statuses == {
            line.entry.id: NodeRunStatus.SUCCEEDED.value,
            line.map.id: NodeRunStatus.SUCCEEDED.value,
        }


class TestAnOnwardStepsGraph:
    def _chain(self):
        """input -> first -> second -> out, the out also reading a side branch."""
        entry = _node("core.input")
        first, second = _node("data.map", MAPPING), _node("data.map", MAPPING)
        side = _node("data.map", MAPPING)
        out = _node("core.output")
        graph = WorkflowGraph(
            entry_node_id=entry.id,
            nodes=(entry, first, second, side, out),
            edges=(
                _edge(entry, first),
                _edge(first, second),
                _edge(entry, side),
                _edge(second, out),
                _edge(side, out),
            ),
        )
        return graph, entry, first, second, side, out

    def test_it_keeps_the_step_what_follows_it_and_the_inputs_of_those(self):
        graph, entry, first, second, side, out = self._chain()
        known = {entry.id: {"payload": {}}, side.id: {"values": {"label": "side"}}}

        narrowed, reused = step_subgraph(graph, first.id, known, onward=True)

        assert {node.id for node in narrowed.nodes} == {
            entry.id,
            first.id,
            second.id,
            side.id,
            out.id,
        }
        assert narrowed.node_by_id[first.id].pinned_output is None
        assert narrowed.node_by_id[second.id].pinned_output is None
        assert narrowed.node_by_id[entry.id].pinned_output == known[entry.id]
        assert narrowed.node_by_id[side.id].pinned_output == known[side.id]
        assert reused == frozenset({entry.id, side.id})

    def test_a_step_two_paths_lead_to_runs_once_after_the_step(self):
        entry = _node("core.input")
        first, left, right = (_node("data.map", MAPPING) for _ in range(3))
        out = _node("core.output")
        graph = WorkflowGraph(
            entry_node_id=entry.id,
            nodes=(entry, first, left, right, out),
            edges=(
                _edge(entry, first),
                _edge(first, left),
                _edge(first, right),
                _edge(left, out),
                _edge(right, out),
            ),
        )

        narrowed, reused = step_subgraph(graph, first.id, {entry.id: {"payload": {}}}, onward=True)

        assert [node.id for node in narrowed.nodes] == [
            entry.id,
            first.id,
            left.id,
            right.id,
            out.id,
        ]
        assert all(
            narrowed.node_by_id[node.id].pinned_output is None for node in (left, right, out)
        )
        assert reused == frozenset({entry.id})

    def test_a_later_step_keeps_its_own_pin_and_an_earlier_pin_is_not_reused(self):
        graph, entry, first, second, _side, _out = self._chain()
        graph = graph.model_copy(
            update={
                "nodes": tuple(
                    node.model_copy(update={"pinned_output": PINNED})
                    if node.id in {entry.id, second.id}
                    else node
                    for node in graph.nodes
                )
            }
        )

        narrowed, reused = step_subgraph(
            graph, first.id, {entry.id: {"payload": {"x": 1}}}, onward=True
        )

        assert narrowed.node_by_id[entry.id].pinned_output == PINNED
        assert narrowed.node_by_id[second.id].pinned_output == PINNED
        assert entry.id not in reused

    def test_a_disabled_or_deciding_step_before_it_is_never_reused(self):
        entry = _node("core.input")
        parked = _node("data.map", MAPPING, disabled=True)
        branch = _node("logic.if")
        step = _node("data.map", MAPPING)
        graph = WorkflowGraph(
            entry_node_id=entry.id,
            nodes=(entry, parked, branch, step),
            edges=(
                _edge(entry, parked),
                _edge(entry, branch),
                _edge(parked, step),
                _edge(branch, step),
            ),
        )
        known = {node_id: {"x": 1} for node_id in (entry.id, parked.id, branch.id)}

        narrowed, reused = step_subgraph(graph, step.id, known, onward=True)

        assert reused == frozenset({entry.id})
        assert narrowed.node_by_id[parked.id].pinned_output is None
        assert narrowed.node_by_id[branch.id].pinned_output is None

    def test_a_loop_after_the_step_comes_whole_and_nothing_in_it_is_reused(self):
        entry, step = _node("core.input"), _node("data.map", MAPPING)
        loop, item = _node("control.foreach"), _node("loop.item")
        item = item.model_copy(update={"scope_id": loop.id})
        graph = derive_scopes(
            WorkflowGraph(
                entry_node_id=entry.id,
                nodes=(entry, step, loop, item),
                edges=(_edge(entry, step), _edge(step, loop)),
            )
        )

        narrowed, reused = step_subgraph(
            graph, step.id, {item.id: {"x": 1}, entry.id: {"payload": {}}}, onward=True
        )

        assert {node.id for node in narrowed.nodes} == {entry.id, step.id, loop.id, item.id}
        assert narrowed.node_by_id[item.id].pinned_output is None
        assert reused == frozenset({entry.id})

    def test_a_loop_body_survives_the_branch_of_a_multi_entry_draft(self):
        first, other = _node("trigger.manual"), _node("trigger.manual")
        step = _node("data.map", MAPPING)
        loop, item = _node("control.foreach"), _node("loop.item")
        item = item.model_copy(update={"scope_id": loop.id})
        graph = derive_scopes(
            WorkflowGraph(
                entry_node_id=first.id,
                nodes=(first, other, step, loop, item),
                edges=(_edge(first, step), _edge(step, loop)),
            )
        )

        branch = entry_graph(graph, first.id)
        assert [scope.scope_node_id for scope in branch.scopes] == [loop.id]

        narrowed, _ = step_subgraph(branch, step.id, {}, onward=True)
        assert item.id in narrowed.node_by_id
        assert [scope.scope_node_id for scope in narrowed.scopes] == [loop.id]
        with pytest.raises(StepNotTestableError) as caught:
            step_subgraph(branch, item.id, {}, onward=True)
        assert caught.value.details["reason"] == "inside_a_loop"

    def test_without_onward_the_known_data_it_handed_on_is_still_reported(self):
        line = _Line()
        known = {line.entry.id: {"payload": {}}}

        narrowed, reused = step_subgraph(line.graph, line.map.id, known)

        assert [node.id for node in narrowed.nodes] == [line.entry.id, line.map.id]
        assert reused == frozenset({line.entry.id})


class TestTheRequest:
    def test_a_step_test_stops_at_the_step_unless_it_goes_onward(self):
        assert WorkflowStepTest(node_id=uuid.uuid4()).onward is False
        assert WorkflowStepTest(node_id=uuid.uuid4(), onward=True).onward is True

    def test_only_a_test_run_tests_a_step(self):
        with pytest.raises(ValidationError, match="Only a test run can test a single step"):
            WorkflowRunStart(workflow_id=uuid.uuid4(), step=WorkflowStepTest(node_id=uuid.uuid4()))

    def test_known_outputs_are_bounded_each_and_together(self):
        with pytest.raises(ValidationError, match="Pinned data may take at most"):
            WorkflowStepTest(
                node_id=uuid.uuid4(), outputs={uuid.uuid4(): {"text": "x" * MAX_PINNED_BYTES}}
            )
        half = {"text": "x" * (MAX_PINNED_BYTES // 2)}
        with pytest.raises(ValidationError, match="Known outputs may take at most"):
            WorkflowStepTest(node_id=uuid.uuid4(), outputs={uuid.uuid4(): half for _ in range(10)})
