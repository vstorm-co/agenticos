"""A workflow step's run says whether a person started the workflow, in both ways one opens."""

import uuid

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.organization import Organization
from app.db.models.user import User
from app.db.models.workflow_run import WorkflowRunStatus
from app.repositories import workflow_run as workflow_run_repo
from app.services.workflow_execution import WorkflowExecutionService
from app.workflows.contracts.io import Binding, LiteralValue
from app.workflows.graph.model import Edge, NodeInstance, NodePosition, WorkflowGraph
from tests.integration.test_workflow_agent_node import _profile
from tests.integration.workflow_run_support import (
    SeededRun,
    drive,
    run_people,
    seed_agent,
    seed_member,
    seed_run,
)

pytestmark = pytest.mark.anyio


def _node(definition_id: str, config: dict[str, object] | None = None) -> NodeInstance:
    return NodeInstance(
        id=uuid.uuid4(),
        definition_id=definition_id,
        definition_version=1,
        config=config or {},
        layout=NodePosition(x=0, y=0),
    )


def _asks(step: NodeInstance, field: str) -> WorkflowGraph:
    """`step` after an entry, asked "Hi" in `field`."""
    entry = _node("core.input")
    edge = Edge(
        id=uuid.uuid4(),
        source_node_id=entry.id,
        source_port="out",
        target_node_id=step.id,
        target_port="in",
    )
    said = Binding(target_node_id=step.id, target_field=field, source=LiteralValue(value="Hi"))
    return WorkflowGraph(
        entry_node_id=entry.id, nodes=(entry, step), edges=(edge,), bindings=(said,)
    )


async def _markers(seeded: SeededRun) -> list[bool | None]:
    async with seeded.factory() as db:
        rows = await db.scalars(
            select(AgentRun.workflow_started_by_person)
            .where(
                AgentRun.organization_id == seeded.org.id,
                AgentRun.surface == RunSurface.WORKFLOW.value,
            )
            .order_by(AgentRun.started_at)
        )
        return list(rows)


async def _agent_step(engine: AsyncEngine, triggered_by: str) -> SeededRun:
    member = await _member(engine)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    agent = await seed_agent(factory, *member)
    graph = _asks(_node("agent.run", {"agent": agent}), "prompt")
    return await seed_run(engine, graph, triggered_by=triggered_by, member=member)


async def _member(engine: AsyncEngine) -> tuple[User, Organization]:
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        member = await seed_member(db)
        await db.commit()
    return member


@pytest.mark.parametrize(
    ("triggered_by", "by_person"),
    [("api", True), ("schedule", False), ("webhook", False), ("workflow_call", False)],
)
async def test_an_agent_steps_run_says_who_started_the_workflow(
    engine: AsyncEngine, triggered_by: str, by_person: bool
) -> None:
    seeded = await _agent_step(engine, triggered_by)

    with run_people():
        finished = await drive(seeded)

    assert finished.status == WorkflowRunStatus.SUCCEEDED.value, finished.error
    assert await _markers(seeded) == [by_person]


@pytest.mark.parametrize(("triggered_by", "by_person"), [("websocket", True), ("schedule", False)])
async def test_a_model_steps_run_says_who_started_the_workflow(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, triggered_by: str, by_person: bool
) -> None:
    async def respond(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        answer = {"category": "support", "reason": "It crashes"}
        return ModelResponse(parts=[ToolCallPart(tool_name=info.output_tools[0].name, args=answer)])

    monkeypatch.setattr(
        "app.agents.model_resolver.build_model", lambda *_args: FunctionModel(respond)
    )
    member = await _member(engine)
    config = {
        "model_profile_id": str(await _profile(engine, member[1])),
        "categories": [
            {"name": "sales", "description": "Wants to buy"},
            {"name": "support", "description": "Needs help"},
        ],
    }
    graph = _asks(_node("ai.classify", config), "text")
    seeded = await seed_run(engine, graph, triggered_by=triggered_by, member=member)

    finished = await drive(seeded)

    assert finished.status == WorkflowRunStatus.SUCCEEDED.value, finished.error
    assert await _markers(seeded) == [by_person]


@pytest.mark.parametrize(("triggered_by", "by_person"), [("api", True), ("schedule", False)])
async def test_a_retry_answers_as_the_run_it_repeats(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, triggered_by: str, by_person: bool
) -> None:
    """Somebody presses Retry, and a scheduled workflow is still not their use of an agent."""
    seeded = await _agent_step(engine, triggered_by)

    async def broken(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        raise RuntimeError("down")

    with monkeypatch.context() as patched:
        patched.setattr(
            "app.agents.model_resolver.build_model", lambda *_args: FunctionModel(broken)
        )
        assert (await drive(seeded)).status == WorkflowRunStatus.FAILED.value

    async with seeded.factory() as db:
        retried = await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)
        await db.commit()
        run = await workflow_run_repo.get_run(db, retried.id, organization_id=seeded.org.id)
    assert run is not None
    again = SeededRun(
        run=run,
        graph=seeded.graph,
        principal=seeded.principal,
        org=seeded.org,
        factory=seeded.factory,
    )
    with run_people():
        finished = await drive(again)

    assert finished.status == WorkflowRunStatus.SUCCEEDED.value, finished.error
    assert await _markers(seeded) == [by_person, by_person]
