"""Stopping a workflow's running agent, against a real Postgres (#4519).

The step runs through the real dispatcher and `AgentRunnerService`; only the model is
a stand-in, one that hangs until the stop cancels it. The stop itself is asked for the
way an operator asks: from another session, while the attempt is in flight.
"""

import asyncio
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.db.models.agent_run import AgentRun
from app.db.models.organization import Organization
from app.db.models.user import User
from app.db.models.workflow_run import NodeAttempt, NodeRun, WorkflowRun
from app.repositories import workflow_run as workflow_run_repo
from app.services.authz.types import Credential, Execution, Principal
from app.services.workflow_execution import WorkflowExecutionService, agent_stop
from app.services.workflow_execution.exceptions import (
    WorkflowRunNotFoundError,
    WorkflowStepNotStoppableError,
)
from app.workflows.contracts.io import Binding, LiteralValue
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph
from tests.integration.workflow_run_support import (
    SeededRun,
    node_statuses,
    run_row,
    seed_agent,
    seed_member,
    seed_run,
    settle,
    start_attempt,
    tick,
)

pytestmark = pytest.mark.anyio


def _graph(agent: dict[str, str]) -> tuple[WorkflowGraph, uuid.UUID, uuid.UUID]:
    """An agent step, then an echo that only a completed agent may reach."""
    ask, after = (
        NodeInstance(
            id=uuid.uuid4(),
            definition_id=definition,
            definition_version=1,
            config=config,
            layout=NodePosition(x=x, y=0),
        )
        for x, (definition, config) in enumerate(
            (("agent.run", {"agent": agent}), ("debug.echo", {"message": "after"}))
        )
    )
    graph = WorkflowGraph(
        entry_node_id=ask.id,
        nodes=(ask, after),
        edges=(
            Edge(
                id=uuid.uuid4(),
                source_node_id=ask.id,
                source_port="out",
                target_node_id=after.id,
                target_port="in",
            ),
        ),
        bindings=(
            Binding(
                target_node_id=ask.id, target_field="prompt", source=LiteralValue(value="Work")
            ),
        ),
    )
    return graph, ask.id, after.id


class _Model:
    """Hangs on its first request; every later one answers at once."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.requests = 0

    async def respond(self, _messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        self.requests += 1
        if self.requests == 1:
            self.entered.set()
            await asyncio.Event().wait()
        return ModelResponse(parts=[TextPart("Done.")])


@contextmanager
def _hanging_model() -> Iterator[_Model]:
    model = _Model()
    with (
        patch("app.agents.model_resolver.build_model", lambda *_args: FunctionModel(model.respond)),
        patch.object(agent_stop, "STOP_POLL_SECONDS", 0.05),
    ):
        yield model


async def _seeded(
    engine: AsyncEngine,
) -> tuple[SeededRun, NodeRun, uuid.UUID, tuple[User, Organization], dict[str, str]]:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        member = await seed_member(db)
        await db.commit()
    agent = await seed_agent(factory, *member)
    graph, _ask, after = _graph(agent)
    seeded = await seed_run(engine, graph, member=member)
    return seeded, await _step(seeded), after, member, agent


async def _step(seeded: SeededRun) -> NodeRun:
    async with seeded.factory() as db:
        return (
            await db.execute(select(NodeRun).where(NodeRun.workflow_run_id == seeded.run.id))
        ).scalar_one()


async def _attempt_and_child(seeded: SeededRun, step: NodeRun) -> tuple[NodeAttempt, AgentRun]:
    async with seeded.factory() as db:
        attempt = (
            await db.execute(select(NodeAttempt).where(NodeAttempt.node_run_id == step.id))
        ).scalar_one()
        child = await db.get(AgentRun, attempt.agent_run_id)
    assert child is not None
    return attempt, child


async def test_cancelling_the_workflow_ends_its_agent_and_leaves_another_run_working(
    engine: AsyncEngine,
) -> None:
    """The reported defect: the run read cancelled while the agent held its worker."""
    seeded, step, _after, member, agent = await _seeded(engine)
    other = await seed_run(engine, _graph(agent)[0], member=member)
    other_step = await _step(other)
    with _hanging_model() as model:
        async with asyncio.timeout(30):
            running = asyncio.create_task(tick(seeded, step.id))
            await model.entered.wait()
            async with seeded.factory() as db:
                await WorkflowExecutionService(db).cancel(seeded.ctx, seeded.run.id)
                await db.commit()
            await tick(other, other_step.id)
            await running

    attempt, child = await _attempt_and_child(seeded, step)
    assert (attempt.status, child.status) == ("failed", "cancelled")
    assert child.ended_at is not None
    # The request was sent and never answered, so the recorded cost is a floor.
    assert child.cost_is_partial and attempt.cost_is_partial
    assert (await run_row(seeded)).status == "cancelled"
    other_attempt, other_child = await _attempt_and_child(other, other_step)
    assert (other_attempt.status, other_child.status) == ("completed", "completed")


async def test_stopping_one_step_fails_it_and_starts_nothing_after_it(engine: AsyncEngine) -> None:
    seeded, step, after, _member, _agent = await _seeded(engine)
    with _hanging_model() as model:
        async with asyncio.timeout(30):
            running = asyncio.create_task(tick(seeded, step.id))
            await model.entered.wait()
            for _ in range(2):
                async with seeded.factory() as db:
                    await WorkflowExecutionService(db).stop_step_agent(
                        seeded.ctx, seeded.run.id, step.id
                    )
                    await db.commit()
            await running

    attempt, child = await _attempt_and_child(seeded, step)
    assert attempt.result["error"]["code"] == "AGENT_STOPPED"
    assert child.status == "cancelled"
    assert model.requests == 1
    run = await run_row(seeded)
    assert run.status == "failed" and run.error["code"] == "AGENT_STOPPED"
    assert (await node_statuses(seeded)).get(after) not in ("running", "succeeded")
    async with seeded.factory() as db:
        with pytest.raises(WorkflowStepNotStoppableError):
            await WorkflowExecutionService(db).stop_step_agent(seeded.ctx, seeded.run.id, step.id)


@pytest.mark.security
async def test_another_organization_cannot_stop_it(engine: AsyncEngine) -> None:
    seeded, step, _after, _member, _agent = await _seeded(engine)
    begun = await start_attempt(seeded, step.id)
    async with seeded.factory() as db:
        outsider, elsewhere = await seed_member(db)
        await db.commit()
        ctx = Principal(
            user_id=outsider.id,
            organization_id=elsewhere.id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        with pytest.raises(WorkflowRunNotFoundError):
            await WorkflowExecutionService(db).stop_step_agent(ctx, seeded.run.id, step.id)
        assert not await workflow_run_repo.agent_stop_requested(
            db, node_run_id=step.id, attempt_no=begun.attempt_no
        )


async def test_a_result_that_arrives_after_the_cancellation_advances_nothing(
    engine: AsyncEngine,
) -> None:
    from app.services.workflow_execution import dispatcher

    seeded, step, after, _member, _agent = await _seeded(engine)
    with _hanging_model() as model:
        model.requests = 1
        begun = await start_attempt(seeded, step.id)
        outcome = await dispatcher.call_handler(begun)
    async with seeded.factory() as db:
        await WorkflowExecutionService(db).cancel(seeded.ctx, seeded.run.id)
        await db.commit()
    await settle(seeded, begun, outcome)

    attempt, _child = await _attempt_and_child(seeded, step)
    assert attempt.status == "completed"
    assert (await run_row(seeded)).status == "cancelled"
    assert (await node_statuses(seeded)).get(after) not in ("pending", "running", "succeeded")


@pytest.mark.parametrize(
    ("caller_status", "stops"),
    [("running", False), ("failed", False), ("cancelled", True), ("budget_exceeded", True)],
)
async def test_a_called_run_stops_with_the_run_that_called_it(
    engine: AsyncEngine, caller_status: str, stops: bool
) -> None:
    caller, calling_step, _after, member, agent = await _seeded(engine)
    called = await seed_run(engine, _graph(agent)[0], member=member)
    step = await _step(called)
    async with called.factory() as db:
        child = await db.get(WorkflowRun, called.run.id)
        parent = await db.get(WorkflowRun, caller.run.id)
        assert child is not None and parent is not None
        child.parent_node_run_id = calling_step.id
        parent.status = caller_status
        await db.commit()
        assert (
            await workflow_run_repo.agent_stop_requested(db, node_run_id=step.id, attempt_no=1)
            is stops
        )


async def test_a_stop_is_for_the_attempt_it_was_asked_of(engine: AsyncEngine) -> None:
    seeded, step, _after, _member, _agent = await _seeded(engine)
    begun = await start_attempt(seeded, step.id)
    async with seeded.factory() as db:
        attempt = await workflow_run_repo.get_latest_attempt(db, node_run_id=step.id)
        assert attempt is not None
        await workflow_run_repo.request_attempt_stop(db, attempt=attempt, at=datetime.now(UTC))
        await db.commit()
        for attempt_no, asked in ((begun.attempt_no, True), (begun.attempt_no + 1, False)):
            assert (
                await workflow_run_repo.agent_stop_requested(
                    db, node_run_id=step.id, attempt_no=attempt_no
                )
                is asked
            )
