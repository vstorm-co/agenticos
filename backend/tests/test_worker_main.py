"""The worker process's start-up: what it sets up once, before it serves (#2219).

A fired routine is an agent run in a process that ran none of the API's
startup. Each Prefect flow run used to set itself up; the worker does it once,
for every job it will run: redaction and tracing before anything logs (#440,
#1700), and the Redis clients a run publishes its Activity, its live browse
view and its browse plans on (#2099, #2128).
"""

import asyncio
from collections.abc import AsyncGenerator, Coroutine
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from starlette.datastructures import State
from starlette.types import ASGIApp

from app.worker import __main__ as worker_main
from app.worker.executors import ChildPool, InProcessExecutor
from app.worker.jobs import Pool

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def live_transport(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    from contextlib import asynccontextmanager

    from app.services import live_turn

    events: list[str] = []

    @asynccontextmanager
    async def transport() -> AsyncGenerator[None]:
        events.append("opened")
        try:
            yield
        finally:
            events.append("closed")

    monkeypatch.setattr(live_turn, "in_worker", transport)
    return events


def test_pools_are_read_from_a_comma_list_and_a_wrong_name_is_refused() -> None:
    assert worker_main.pools_from(" agent , ingest ") == [Pool.AGENT, Pool.INGEST]
    with pytest.raises(ValueError, match="at least one pool"):
        worker_main.pools_from(" , ")
    with pytest.raises(ValueError):
        worker_main.pools_from("agent,gpu")


def test_ingestion_runs_in_child_processes_and_the_rest_on_the_loop() -> None:
    executors = worker_main.executors_for([Pool.AGENT, Pool.INGEST, Pool.SYSTEM])
    assert isinstance(executors[Pool.INGEST], ChildPool)
    assert isinstance(executors[Pool.AGENT], InProcessExecutor)
    assert isinstance(executors[Pool.SYSTEM], InProcessExecutor)

    ingest = executors[Pool.INGEST]
    assert isinstance(ingest, ChildPool)
    assert ingest.handlers == "app.worker.handlers:ingest"


def test_by_default_eval_runs_have_a_pool_and_a_capacity_of_their_own() -> None:
    """An eval holds its slot for hours; sharing the agent pool's left API runs waiting."""
    from app.core.config import settings
    from app.worker import jobs

    executors = worker_main.executors_for(worker_main.pools_from(settings.WORKER_POOLS))

    assert jobs.RUN_EVAL.pool is Pool.EVAL
    assert {jobs.RUN_AGENT.pool, jobs.FIRE_TRIGGER.pool} == {Pool.AGENT}
    assert isinstance(executors[Pool.EVAL], InProcessExecutor)
    assert executors[Pool.EVAL] is not executors[Pool.AGENT]


def test_workflow_nodes_get_a_pool_of_their_own_with_its_own_concurrency() -> None:
    assert worker_main.pools_from("workflow") == [Pool.WORKFLOW]
    with patch.object(worker_main.settings, "WORKER_WORKFLOW_CONCURRENCY", 3):
        executors = worker_main.executors_for([Pool.AGENT, Pool.WORKFLOW])
    workflow = executors[Pool.WORKFLOW]
    assert isinstance(workflow, InProcessExecutor)
    assert workflow is not executors[Pool.AGENT]
    assert workflow._free._value == 3  # the semaphore the concurrency sets


def test_meeting_bots_hold_a_pool_of_their_own_never_an_agent_slot() -> None:
    """A bot holds its slot for the whole call; in the agent pool four of them left runs waiting."""
    from app.worker import jobs

    assert jobs.RUN_MEETING_BOT.pool is Pool.MEETING
    assert Pool.MEETING in worker_main.pools_from(worker_main.settings.WORKER_POOLS)
    with patch.object(worker_main.settings, "WORKER_MEETING_CONCURRENCY", 2):
        executors = worker_main.executors_for([Pool.AGENT, Pool.MEETING])
    meeting = executors[Pool.MEETING]
    assert isinstance(meeting, InProcessExecutor)
    assert meeting is not executors[Pool.AGENT]
    assert meeting._free._value == 2  # the semaphore the concurrency sets


def test_a_worker_serving_only_ingestion_loads_no_handler_itself() -> None:
    with patch.object(worker_main, "production") as production:
        executors = worker_main.executors_for([Pool.INGEST])
    production.assert_not_called()
    assert list(executors) == [Pool.INGEST]


def test_the_ingest_handlers_are_exactly_the_ingest_pools_kinds() -> None:
    from app.worker import handlers, jobs

    assert set(handlers.ingest()) == {
        task.kind for task in jobs.TASKS.values() if task.pool is Pool.INGEST
    }
    assert set(handlers.ingest()) <= set(handlers.production())


def test_every_kind_a_handler_runs_is_one_the_worker_knows() -> None:
    """A kind missing from `jobs.TASKS` fails permanently the moment it is claimed."""
    from app.worker import handlers, jobs

    assert set(handlers.production()) <= set(jobs.TASKS)


def test_main_sets_redaction_and_tracing_up_before_it_serves() -> None:
    order: list[str] = []

    def served(coroutine: Coroutine[object, object, None]) -> None:
        order.append("serve")
        coroutine.close()

    with (
        patch.object(worker_main, "setup_logging", side_effect=lambda: order.append("logging")),
        patch.object(
            worker_main, "setup_worker_observability", side_effect=lambda: order.append("tracing")
        ),
        patch.object(worker_main.asyncio, "run", side_effect=served),
        patch("sys.argv", ["app.worker", "--pools", "system"]),
    ):
        worker_main.main()

    assert order == ["logging", "tracing", "serve"]


async def test_serve_connects_what_a_fired_run_publishes_on_and_declares_the_schedules() -> None:
    worker = MagicMock()
    worker.run = AsyncMock()
    connected = {name: AsyncMock() for name in ("change_feed", "live_browse", "browse_plans")}
    declared = AsyncMock()

    class _Session:
        async def __aenter__(self) -> MagicMock:
            return MagicMock()

        async def __aexit__(self, *_: object) -> bool:
            return False

    with (
        patch("app.services.change_feed.connect_in_worker", connected["change_feed"]),
        patch("app.services.live_browse.connect_in_worker", connected["live_browse"]),
        patch("app.services.browse_plans.connect_in_worker", connected["browse_plans"]),
        patch.object(worker_main, "claim_pooled_engines") as claimed,
        patch.object(worker_main, "get_db_context", lambda: _Session()),
        # The platform's MCP server reads the deployment's name as it starts.
        patch("app.services.platform_mcp.get_db_context", lambda: _Session()),
        patch(
            "app.services.deployment_settings.deployment_settings_repo.get",
            new=AsyncMock(return_value=None),
        ),
        patch.object(worker_main.schedules, "declare", declared),
        patch.object(worker_main, "Worker", return_value=worker) as built,
        patch.object(worker_main, "close_db", new=AsyncMock()) as closed,
    ):
        await worker_main.serve([Pool.SYSTEM])

    claimed.assert_called_once_with()
    for connect in connected.values():
        connect.assert_awaited_once_with()
    assert declared.await_args.args[1] is worker_main.schedules.SCHEDULES
    assert declared.await_args.kwargs["now"] <= datetime.now(UTC)
    settings = built.call_args.kwargs["settings"]
    assert settings.worker_id.startswith(f"{settings.hostname}:")
    worker.run.assert_awaited_once()
    closed.assert_awaited_once_with()


@pytest.mark.parametrize("pool", [Pool.AGENT, Pool.WORKFLOW, Pool.SYSTEM, Pool.INGEST])
@pytest.mark.parametrize("fails", [False, True])
async def test_worker_keeps_its_platform_mcp_alive_until_agent_jobs_drain(
    monkeypatch: pytest.MonkeyPatch, pool: Pool, fails: bool, live_transport: list[str]
) -> None:
    from contextlib import asynccontextmanager

    from app.main import app
    from app.services import platform_mcp

    order: list[str] = []
    marker = object()
    monkeypatch.setattr(app.state, "platform_mcp", None, raising=False)

    @asynccontextmanager
    async def serving_mcp(application: ASGIApp, state: State) -> AsyncGenerator[None]:
        assert application is app and state is app.state
        order.append("mcp started")
        state.platform_mcp = marker
        try:
            yield
        finally:
            order.append("mcp stopped")
            state.platform_mcp = None

    @asynccontextmanager
    async def session() -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    async def run(_stop: asyncio.Event) -> None:
        assert app.state.platform_mcp is (None if pool is Pool.INGEST else marker)
        assert live_transport == ([] if pool is Pool.INGEST else ["opened"])
        order.append("jobs drained")
        if fails:
            raise RuntimeError("worker failed")

    async def close() -> None:
        order.append("db closed")

    worker = MagicMock()
    worker.run = run
    with (
        patch("app.services.change_feed.connect_in_worker", new=AsyncMock()),
        patch("app.services.live_browse.connect_in_worker", new=AsyncMock()),
        patch("app.services.browse_plans.connect_in_worker", new=AsyncMock()),
        patch.object(worker_main, "claim_pooled_engines"),
        patch.object(worker_main, "get_db_context", session),
        patch.object(worker_main.schedules, "declare", new=AsyncMock()),
        patch.object(worker_main, "executors_for", return_value={}),
        patch.object(worker_main, "Worker", return_value=worker),
        patch.object(worker_main, "close_db", close),
        patch.object(platform_mcp, "serve_platform_mcp", serving_mcp),
    ):
        if fails:
            with pytest.raises(RuntimeError, match="worker failed"):
                await worker_main.serve([pool])
        else:
            await worker_main.serve([pool])
    assert app.state.platform_mcp is None
    assert live_transport == ([] if pool is Pool.INGEST else ["opened", "closed"])
    assert order == (
        ["jobs drained", "db closed"]
        if pool is Pool.INGEST
        else ["mcp started", "jobs drained", "mcp stopped", "db closed"]
    )
