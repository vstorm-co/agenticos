"""**Try** measures a step on its cases, so its runs are marked and nobody is said to use them.

**Test step** starts the same kind of run for the person who pressed it, and stays theirs.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.db.models.agent_run import AgentRun, RunSource
from app.db.models.workflow_eval import WorkflowEvalRun
from app.db.models.workflow_run import WorkflowRun, WorkflowRunStatus
from app.repositories import agent_run as agent_run_repo
from app.repositories import workflow_run as workflow_run_repo
from app.repositories.agent_run import RunFilters
from app.services.workflow_execution import WorkflowExecutionService
from tests.integration.test_workflow_questions import _answer, _seed
from tests.integration.test_workflow_started_by_person import _agent_step, _asks, _member, _node
from tests.integration.workflow_run_support import (
    SeededRun,
    drive,
    run_people,
    seed_agent,
    seed_run,
)

pytestmark = pytest.mark.anyio


async def _try(seeded: SeededRun, *runs: WorkflowRun) -> None:
    """Record `runs` as one try of the step's cases, as **Try** does when it starts them."""
    async with seeded.factory() as db:
        db.add(
            WorkflowEvalRun(
                organization_id=seeded.org.id,
                workflow_id=seeded.run.workflow_id,
                node_instance_id=seeded.graph.nodes[-1].id,
                started_by_user_id=seeded.principal.id,
                cases=[
                    {"eval_id": str(uuid.uuid4()), "workflow_run_id": None, "refused": "Busy"},
                    *(
                        {
                            "eval_id": str(uuid.uuid4()),
                            "workflow_run_id": str(run.id),
                            "refused": None,
                        }
                        for run in runs
                    ),
                ],
            )
        )
        await db.commit()


async def _marks(seeded: SeededRun) -> list[tuple[bool, bool | None]]:
    async with seeded.factory() as db:
        rows = await db.execute(
            select(AgentRun.is_test, AgentRun.workflow_started_by_person)
            .where(AgentRun.organization_id == seeded.org.id)
            .order_by(AgentRun.started_at)
        )
        return [(is_test, by_person) for is_test, by_person in rows]


async def _again(seeded: SeededRun) -> SeededRun:
    """A retry of the seeded run, started from its own page."""
    async with seeded.factory() as db:
        retried = await WorkflowExecutionService(db).retry(seeded.ctx, seeded.run.id)
        await db.commit()
        run = await workflow_run_repo.get_run(db, retried.id, organization_id=seeded.org.id)
    assert run is not None
    return SeededRun(
        run=run,
        graph=seeded.graph,
        principal=seeded.principal,
        org=seeded.org,
        factory=seeded.factory,
    )


async def test_a_tried_case_is_measured_and_test_step_is_its_persons_own_use(
    engine: AsyncEngine,
) -> None:
    member = await _member(engine)
    agent = await seed_agent(async_sessionmaker(engine, expire_on_commit=False), *member)
    graph = _asks(_node("agent.run", {"agent": agent}), "prompt")
    tested = await seed_run(engine, graph, member=member)
    tried = await seed_run(engine, graph, member=member)
    await _try(tried, tried.run)

    with run_people():
        for seeded in (tested, tried):
            finished = await drive(seeded)
            assert finished.status == WorkflowRunStatus.SUCCEEDED.value, finished.error

    assert await _marks(tried) == [(False, True), (True, True)]
    now = datetime.now(UTC)
    window = {
        "organization_id": tried.org.id,
        "start": now - timedelta(hours=1),
        "end": now + timedelta(hours=1),
    }
    async with tried.factory() as db:
        totals = await agent_run_repo.window_aggregates(db, **window)
        people = await agent_run_repo.usage_by_user(db, **window, limit=10)
        by_source = {
            source: (
                await agent_run_repo.list_runs(
                    db, organization_id=tried.org.id, filters=RunFilters(source=source), limit=10
                )
            )[1]
            for source in RunSource
        }
    assert (totals.total, totals.distinct_users) == (1, 1)
    assert [person.runs for person in people.rows] == [1]
    assert by_source == {
        RunSource.CONVERSATION: 1,
        RunSource.PERSON: 1,
        RunSource.EVALUATION: 1,
        RunSource.SYSTEM: 0,
        RunSource.PLATFORM_WORK: 0,
    }


async def test_a_try_marks_the_runs_it_started_and_no_other_of_its_workflow(
    engine: AsyncEngine,
) -> None:
    seeded = await _agent_step(engine, "api")
    await _try(seeded)

    with run_people():
        await drive(seeded)

    assert await _marks(seeded) == [(False, True)]


async def test_a_failed_case_retried_from_its_own_page_is_use(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded = await _agent_step(engine, "api")
    await _try(seeded, seeded.run)

    async def broken(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        raise RuntimeError("down")

    with monkeypatch.context() as patched:
        patched.setattr(
            "app.agents.model_resolver.build_model", lambda *_args: FunctionModel(broken)
        )
        assert (await drive(seeded)).status == WorkflowRunStatus.FAILED.value
    with run_people():
        assert (await drive(await _again(seeded))).status == WorkflowRunStatus.SUCCEEDED.value

    assert await _marks(seeded) == [(True, True), (False, True)]


async def test_a_tried_case_that_asks_a_question_goes_on_once_it_is_answered(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded, _planner = await _seed(engine, monkeypatch, rounds=1)
    await _try(seeded, seeded.run)

    assert (await drive(seeded)).status == WorkflowRunStatus.WAITING_FOR_USER.value
    await _answer(seeded, "question-1")

    assert (await drive(seeded)).status == WorkflowRunStatus.SUCCEEDED.value
    assert await _marks(seeded) == [(True, True)]
