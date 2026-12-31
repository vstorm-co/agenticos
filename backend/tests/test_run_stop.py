"""A stopped run starts nothing more, and says whether it cut off a call that may have acted."""

import asyncio
from types import SimpleNamespace
from typing import Any, cast

import pytest
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.tools import RunContext, ToolDefinition

from app.agents.deps import AgentDeps
from app.agents.isolation import DELEGATION, ToolClass
from app.agents.native_model_spec import NativeContext
from app.agents.stop_guard import StopGuard
from app.core.run_stop import RunStopped, StopGate, current_gate, gated

pytestmark = pytest.mark.anyio

_CTX = cast(RunContext[AgentDeps], SimpleNamespace())
_TOOLS = {
    "send_email": ToolClass(tool_id="capability:gmail.send", read_only=False),
    "search_documents": ToolClass(tool_id="capability:knowledge.search_documents", read_only=True),
    "task": ToolClass(tool_id=DELEGATION, read_only=True),
}


async def _cut_off(
    gate: StopGate, name: str, *, args: dict[str, Any] | None = None, metadata: Any = None
) -> None:
    """Stop the run while `name` is executing, and wait for the call to end."""
    entered = asyncio.Event()

    async def handler(_args: dict[str, Any]) -> Any:
        entered.set()
        await asyncio.Event().wait()

    with gated(gate):
        call = asyncio.create_task(
            StopGuard(tools=_TOOLS, remote_delegates=frozenset({"partner"})).wrap_tool_execute(
                _CTX,
                call=ToolCallPart(tool_name=name, args=args or {}),
                tool_def=ToolDefinition(name=name, metadata=metadata),
                args=args or {},
                handler=handler,
            )
        )
    await entered.wait()
    gate.stopped = True
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call


@pytest.mark.parametrize(
    ("name", "args", "metadata", "unknown"),
    [
        ("send_email", None, None, True),
        ("undeclared", None, None, True),
        ("search_documents", None, None, False),
        ("tracker_list", None, {"annotations": {"readOnlyHint": True}}, False),
        ("tracker_create", None, {"annotations": {"readOnlyHint": False}}, True),
        ("tracker_create", None, {"annotations": None}, True),
        ("task", {"subagent_type": "researcher"}, None, False),
        ("task", {"subagent_type": "partner"}, None, True),
    ],
)
async def test_only_a_call_that_may_have_acted_leaves_the_outcome_unknown(
    name: str, args: dict[str, Any] | None, metadata: Any, unknown: bool
) -> None:
    gate = StopGate()
    await _cut_off(gate, name, args=args, metadata=metadata)
    assert gate.outcome_unknown is unknown


async def test_a_stopped_run_starts_no_tool_and_no_model_request() -> None:
    gate = StopGate(stopped=True)
    started: list[str] = []

    async def handler(_args: dict[str, Any]) -> None:
        started.append("tool")

    with gated(gate), pytest.raises(RunStopped):
        await StopGuard(tools=_TOOLS).wrap_tool_execute(
            _CTX,
            call=ToolCallPart(tool_name="search_documents", args={}),
            tool_def=ToolDefinition(name="search_documents"),
            args={},
            handler=handler,
        )
    with pytest.raises(RunStopped):
        await gate.check()
    assert started == []
    assert gate.outcome_unknown is False


async def test_a_call_that_answers_during_the_stop_is_known() -> None:
    gate = StopGate()
    with gate.acting():
        gate.stopped = True
        assert gate.outcome_unknown
    assert not gate.outcome_unknown


async def test_a_failure_before_the_stop_is_not_an_unknown_outcome() -> None:
    gate = StopGate()
    with pytest.raises(ValueError), gate.acting():
        raise ValueError
    gate.stopped = True
    assert not gate.outcome_unknown


async def test_a_run_nothing_can_stop_just_runs_its_tools() -> None:
    async def handler(args: dict[str, Any]) -> Any:
        return args["q"]

    assert current_gate() is None
    result = await StopGuard().wrap_tool_execute(
        _CTX,
        call=ToolCallPart(tool_name="send_email", args={"q": "x"}),
        tool_def=ToolDefinition(name="send_email"),
        args={"q": "x"},
        handler=handler,
    )
    assert result == "x"


@pytest.mark.parametrize("stopped", [False, True])
async def test_a_native_runtime_cut_off_mid_request_leaves_the_outcome_unknown(
    stopped: bool,
) -> None:
    """It calls its own tools inside the request, where nothing here can see them."""
    gate = StopGate()

    async def handler(_request: ModelRequestContext) -> Any:
        gate.stopped = stopped
        raise ConnectionError

    with gated(gate), pytest.raises(ConnectionError):
        await NativeContext().wrap_model_request(
            _CTX, request_context=cast(ModelRequestContext, None), handler=handler
        )
    assert gate.outcome_unknown is stopped
