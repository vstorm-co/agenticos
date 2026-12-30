"""A workflow stop reaches the agent its worker is running, and nothing else on that worker."""

import asyncio
import contextlib
import uuid
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastmcp import Client, FastMCP
from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.agents.model_context import check_model_context
from app.agents.stop_guard import StopGuard
from app.core.run_stop import RunAbandoned, RunStopped, current_gate
from app.services.workflow_execution import agent_stop, context

pytestmark = pytest.mark.anyio


def _dispatch() -> context.DispatchContext:
    return context.DispatchContext(
        organization_id=uuid.uuid4(),
        workflow_run_id=uuid.uuid4(),
        node_run_id=uuid.uuid4(),
        node_instance_id=uuid.uuid4(),
        attempt_no=1,
        auth=MagicMock(),
        resumed_agent_run_id=None,
    )


@dataclass
class Signal:
    """Which steps were asked to stop, as the database would answer."""

    stopped: set[uuid.UUID] = field(default_factory=set)
    failures: int = 0
    reads: int = 0

    async def requested(self, _db: Any, *, node_run_id: uuid.UUID, attempt_no: int) -> bool:
        self.reads += 1
        if self.failures:
            self.failures -= 1
            raise ConnectionError("database went away")
        return node_run_id in self.stopped


@pytest.fixture
def signal() -> Iterator[Signal]:
    @asynccontextmanager
    async def database() -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    state = Signal()
    with (
        patch.object(agent_stop, "get_db_context", database),
        patch.object(agent_stop, "STOP_POLL_SECONDS", 0.001),
        patch.object(agent_stop, "STOP_GRACE_SECONDS", 1),
        patch.object(agent_stop.workflow_run_repo, "agent_stop_requested", state.requested),
    ):
        yield state


async def test_outside_a_workflow_step_nothing_is_watched(signal: Signal) -> None:
    async def work() -> str:
        assert current_gate() is None
        return "answer"

    assert await agent_stop.run_stoppable(uuid.uuid4(), work) == "answer"
    assert signal.reads == 0


async def test_an_answer_ends_the_watch(signal: Signal) -> None:
    async def nested() -> str:
        return "inner"

    async def work() -> str:
        await asyncio.sleep(0.01)
        # A run started inside this one is stopped with it, not watched again.
        return await agent_stop.run_stoppable(uuid.uuid4(), nested)

    with context.dispatching_as(_dispatch()) as scope:
        assert await agent_stop.run_stoppable(uuid.uuid4(), work) == "inner"
    reads = signal.reads
    await asyncio.sleep(0.01)
    assert reads > 1 and signal.reads == reads
    assert scope.agent_stop_unknown is None


async def test_a_failure_keeps_its_identity(signal: Signal) -> None:
    failure = ValueError("model failed")

    async def work() -> None:
        raise failure

    with context.dispatching_as(_dispatch()), pytest.raises(ValueError) as raised:
        await agent_stop.run_stoppable(uuid.uuid4(), work)
    assert raised.value is failure


async def test_a_stop_that_came_first_means_the_agent_never_starts(signal: Signal) -> None:
    dispatch = _dispatch()
    signal.stopped.add(dispatch.node_run_id)

    async def work() -> None:
        pytest.fail("No model may start after a stop")

    with context.dispatching_as(dispatch) as scope, pytest.raises(RunStopped):
        await agent_stop.run_stoppable(uuid.uuid4(), work)
    assert scope.agent_stop_unknown is False


async def test_a_stop_ends_its_own_agent_and_no_other_on_the_same_worker(signal: Signal) -> None:
    stopped, unrelated = _dispatch(), _dispatch()
    both = asyncio.Barrier(3)
    finish = asyncio.Event()
    cleaned: list[str] = []

    async def step(dispatch: context.DispatchContext, name: str) -> str:
        async def work() -> str:
            await both.wait()
            try:
                await finish.wait()
            finally:
                cleaned.append(name)
            await check_model_context()
            return name

        with context.dispatching_as(dispatch):
            return await agent_stop.run_stoppable(uuid.uuid4(), work)

    first = asyncio.create_task(step(stopped, "stopped"))
    second = asyncio.create_task(step(unrelated, "unrelated"))
    await both.wait()
    signal.stopped.add(stopped.node_run_id)

    with pytest.raises(RunStopped) as raised:
        await first
    assert raised.value.outcome_unknown is False and raised.value.abandoned is False
    assert cleaned == ["stopped"] and not second.done()
    finish.set()
    assert await second == "unrelated"


async def test_a_failed_check_is_asked_again(signal: Signal) -> None:
    dispatch = _dispatch()
    signal.failures = 2

    async def work() -> None:
        signal.stopped.add(dispatch.node_run_id)
        await asyncio.Event().wait()

    with context.dispatching_as(dispatch), pytest.raises(RunStopped):
        await agent_stop.run_stoppable(uuid.uuid4(), work)


async def test_an_agent_that_swallows_its_cancellation_can_ask_no_model_again(
    signal: Signal,
) -> None:
    dispatch = _dispatch()
    requests: list[str] = []

    async def work() -> None:
        signal.stopped.add(dispatch.node_run_id)
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.Event().wait()
        await check_model_context()
        requests.append("sent")

    with context.dispatching_as(dispatch) as scope, pytest.raises(RunStopped):
        await agent_stop.run_stoppable(uuid.uuid4(), work)
    assert requests == []
    assert scope.agent_stop_unknown is False


@pytest.mark.parametrize("answers", [True, False])
async def test_what_the_agent_does_while_winding_down(signal: Signal, answers: bool) -> None:
    """A finished answer is kept for settlement; a cleanup error does not hide the stop."""
    dispatch = _dispatch()

    async def work() -> str:
        signal.stopped.add(dispatch.node_run_id)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            if not answers:
                raise RuntimeError("cleanup failed") from None
        return "finished anyway"

    with context.dispatching_as(dispatch) as scope:
        if answers:
            assert await agent_stop.run_stoppable(uuid.uuid4(), work) == "finished anyway"
            assert scope.agent_stop_unknown is None
        else:
            with pytest.raises(RunStopped):
                await agent_stop.run_stoppable(uuid.uuid4(), work)
            assert scope.agent_stop_unknown is False


@pytest.mark.parametrize("ending", ["returns", "raises", "cancelled"])
async def test_an_agent_that_will_not_let_go_is_left_behind_with_its_outcome_unknown(
    signal: Signal, ending: str
) -> None:
    dispatch = _dispatch()
    release = asyncio.Event()

    async def work() -> None:
        signal.stopped.add(dispatch.node_run_id)
        while not release.is_set():
            try:
                await release.wait()
            except asyncio.CancelledError:
                continue
        if ending == "raises":
            raise RuntimeError
        if ending == "cancelled":
            raise asyncio.CancelledError

    with (
        patch.object(agent_stop, "STOP_GRACE_SECONDS", 0.01),
        context.dispatching_as(dispatch) as scope,
        pytest.raises(RunStopped) as raised,
    ):
        await agent_stop.run_stoppable(uuid.uuid4(), work)
    assert raised.value.abandoned and raised.value.outcome_unknown
    assert scope.agent_stop_unknown is True

    (left,) = agent_stop._abandoned
    release.set()
    await asyncio.wait({left})
    await asyncio.sleep(0)
    assert not agent_stop._abandoned


@pytest.mark.parametrize("stopping", [False, True])
async def test_the_workers_own_cancellation_ends_the_agent_and_propagates(
    signal: Signal, stopping: bool
) -> None:
    dispatch = _dispatch()
    entered, winding = asyncio.Event(), asyncio.Event()

    async def work() -> None:
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            winding.set()
            if stopping:
                await asyncio.Event().wait()

    async def step() -> None:
        with context.dispatching_as(dispatch):
            await agent_stop.run_stoppable(uuid.uuid4(), work)

    running = asyncio.create_task(step())
    await entered.wait()
    if stopping:
        signal.stopped.add(dispatch.node_run_id)
        await winding.wait()
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert winding.is_set()
    for left in list(agent_stop._abandoned):
        left.cancel()
        await asyncio.wait({left})


@pytest.mark.parametrize("cancellations", [1, 2])
async def test_a_time_limit_that_leaves_the_agent_behind_says_so_and_still_times_out(
    signal: Signal, cancellations: int
) -> None:
    release, winding = asyncio.Event(), asyncio.Event()
    raised: list[BaseException] = []

    async def work() -> None:
        while not release.is_set():
            try:
                await release.wait()
            except asyncio.CancelledError:
                winding.set()

    async def step() -> None:
        with context.dispatching_as(_dispatch()):
            try:
                async with asyncio.timeout(0.01):
                    try:
                        await agent_stop.run_stoppable(uuid.uuid4(), work)
                    except asyncio.CancelledError as exc:
                        raised.append(exc)
                        raise
            except TimeoutError as exc:
                raised.append(exc)

    grace = 0.01 if cancellations == 1 else 10
    with patch.object(agent_stop, "STOP_GRACE_SECONDS", grace):
        running = asyncio.create_task(step())
        if cancellations == 2:
            await winding.wait()
            running.cancel()
        await asyncio.wait({running}, timeout=5)

    assert isinstance(raised[0], RunAbandoned)
    # A second cancellation is the worker's own, and outranks the time limit.
    assert running.cancelled() is (cancellations == 2)
    assert (len(raised) == 2) is (cancellations == 1)
    (left,) = agent_stop._abandoned
    release.set()
    await asyncio.wait({left})


async def test_a_cancellation_that_crosses_with_the_answer_still_propagates(
    signal: Signal,
) -> None:
    done = asyncio.Event()

    async def work() -> str:
        done.set()
        return "answer"

    async def step() -> None:
        with context.dispatching_as(_dispatch()):
            await agent_stop.run_stoppable(uuid.uuid4(), work)

    running = asyncio.create_task(step())
    await done.wait()
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running


@pytest.mark.parametrize("read_only", [True, False])
async def test_the_mcp_server_is_told_its_request_was_cancelled(
    signal: Signal, read_only: bool
) -> None:
    """End to end through the real agent loop and MCP client: the call at the server ends."""
    dispatch = _dispatch()
    server: FastMCP = FastMCP("tracker")
    entered, cancelled = asyncio.Event(), asyncio.Event()
    calls = 0

    @server.tool(annotations={"readOnlyHint": read_only})
    async def slow() -> str:
        nonlocal calls
        calls += 1
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return "never"

    def ask(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        if len(messages) > 1:
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(parts=[ToolCallPart(tool_name="slow", args={})])

    agent = Agent(
        FunctionModel(ask), toolsets=[MCPToolset(Client(server))], capabilities=[StopGuard()]
    )

    async def step() -> None:
        with context.dispatching_as(dispatch) as scope:
            try:
                await agent_stop.run_stoppable(uuid.uuid4(), lambda: agent.run("Look it up"))
            finally:
                assert scope.agent_stop_unknown is not read_only

    running = asyncio.create_task(step())
    async with asyncio.timeout(10):
        await entered.wait()
        signal.stopped.add(dispatch.node_run_id)
        with pytest.raises(RunStopped):
            await running
        await cancelled.wait()
    assert calls == 1
