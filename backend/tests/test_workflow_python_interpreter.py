"""A workflow host call is a durable yield, not an in-process Python callback."""

import base64
import hashlib
import json
import shutil
import zlib
from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import anyio
import pytest
from pydantic_monty import AsyncFutureSnapshot, AsyncMonty, AsyncMontySession

from app.services.workflow_execution import context
from app.workflows.contracts.results import Completed, Failed, NodeResult
from app.workflows.contracts.script import ScriptActionRequest, ScriptResume
from app.workflows.nodes.code_python_actions import _handler
from app.workflows.nodes.code_python_simple import PythonSimpleInput
from app.workflows.python_actions import PythonActionsConfig

pytestmark = pytest.mark.anyio


async def segment(
    code: str, *, resume: ScriptResume | None = None, timeout_seconds: float = 10
) -> NodeResult:
    config = PythonActionsConfig(
        code=code, actions={"echo": {"type": "debug.echo"}}, timeout_seconds=timeout_seconds
    )
    with patch.object(
        context, "current", return_value=Mock(node_run_id=uuid4(), script_resume=resume)
    ):
        return await _handler.handle(config, PythonSimpleInput(args={"items": [1, 2]}))


async def test_the_interpreter_continues_the_loop_in_a_new_session_after_each_call():
    code = "out = []\nfor i in args['items']:\n print(i)\n out.append(echo(message=str(i))['echoed'])\nout"
    result = await segment(code)
    for index, expected in enumerate(["1", "2"]):
        assert isinstance(result, ScriptActionRequest)
        assert (result.index, result.alias, result.inputs) == (index, "echo", {"message": expected})
        result = await segment(
            code,
            resume=ScriptResume(
                checkpoint=result.checkpoint,
                index=index,
                alias="echo",
                stdout=result.stdout,
                output={"echoed": expected},
            ),
        )
    assert isinstance(result, Completed)
    assert result.output.result == ["1", "2"]
    assert result.output.stdout == "1\n2\n"


@pytest.mark.parametrize("second_segment_seconds", [0, 0.35], ids=["paused", "over-budget"])
async def test_feed_timeout_carries_across_checkpoints_without_charging_the_pause(
    second_segment_seconds: float,
) -> None:
    budget = 0.5
    code = (
        "import time\n"
        "def busy_for(seconds):\n"
        "    until = time.monotonic() + seconds\n"
        "    while time.monotonic() < until:\n"
        "        pass\n"
        "busy_for(0.35)\n"
        "echo()\n"
        f"busy_for({second_segment_seconds})\n"
        "42"
    )
    first = await segment(code, timeout_seconds=budget)
    assert isinstance(first, ScriptActionRequest)
    await anyio.sleep(budget)
    outcome = await segment(
        code,
        timeout_seconds=budget,
        resume=ScriptResume(
            checkpoint=first.checkpoint, index=0, alias="echo", stdout=first.stdout, output={}
        ),
    )
    if second_segment_seconds:
        assert isinstance(outcome, Failed)
        assert outcome.error.code == "PYTHON_ERROR"
        assert "feed time limit exceeded" in outcome.error.message
    else:
        assert isinstance(outcome, Completed)
        assert outcome.output.result == 42


@pytest.mark.parametrize(
    ("code", "failure"),
    [
        ("missing()", "PYTHON_ACTION_UNKNOWN"),
        ("echo(42)", "PYTHON_ACTION_ARGUMENTS"),
        ("echo(message={1, 2})", "PYTHON_ACTION_ARGUMENTS"),
        ("echo(message=float('inf'))", "PYTHON_ACTION_ARGUMENTS"),
        ("{1, 2}", "PYTHON_OUTPUT_NOT_JSON"),
        ("not_a_variable", "PYTHON_ERROR"),
        ("open('/forbidden').read()", "PYTHON_ERROR"),
    ],
)
async def test_invalid_calls_never_yield_a_request(code: str, failure: str):
    result = await segment(code)
    assert isinstance(result, Failed)
    assert result.error.code == failure
    assert not result.error.retryable


async def test_clips_prints_across_segments():
    result = await segment("print('x' * 9000)\n42")
    assert isinstance(result, Completed)
    assert result.output.result == 42
    assert len(result.output.stdout) == _handler.MAX_OUTPUT_CHARS


@pytest.mark.parametrize("damage", ["runtime", "digest", "alias", "encoding", "size"])
async def test_invalid_checkpoint_does_not_restart_the_script(
    damage: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = "echo(message='first')"
    first = await segment(code)
    assert isinstance(first, ScriptActionRequest)
    if damage == "size":
        # Keep the snapshot otherwise valid so only the size guard can reject it.
        monkeypatch.setattr(_handler, "_MAX_SNAPSHOT", 1)
    runtime, digest, data = first.checkpoint.split(":")
    state = ScriptResume(
        index=0,
        alias="wrong" if damage == "alias" else "echo",
        stdout="",
        output={},
        checkpoint=":".join(
            [
                "wrong" if damage == "runtime" else runtime,
                "wrong" if damage == "digest" else digest,
                "!" if damage == "encoding" else data,
            ]
        ),
    )
    result = await segment(code, resume=state)
    assert isinstance(result, Failed)
    assert result.error.code == "PYTHON_CHECKPOINT_INVALID"
    assert result.error.bypassable is False
    assert not result.error.retryable
    if damage == "runtime":
        assert result.error.message == (
            "The checkpoint was saved by another interpreter version. Use Retry from failed step."
        )
    else:
        assert "another interpreter version" not in result.error.message


# Monty 1.6.0 at the first `echo`, as `_encode` writes it; `uv run --with pydantic-monty==1.6.0`.
_PARKED_ON_MONTY_1_6 = json.loads(
    (Path(__file__).parent / "fixtures" / "python_actions_checkpoint_monty_1_6.json").read_text()
)


def _resume_parked_on_monty_1_6() -> ScriptResume:
    return ScriptResume(
        index=0,
        alias=_PARKED_ON_MONTY_1_6["alias"],
        stdout="",
        output={"message": "first"},
        checkpoint=_PARKED_ON_MONTY_1_6["checkpoint"],
    )


@pytest.mark.security
async def test_a_script_parked_on_monty_1_6_is_refused_before_any_action():
    """An interpreter upgrade fails a paused step instead of resuming it.

    The checkpoint was written by a real Monty 1.6.0. Nothing is restored and no
    further action is requested: the step fails, and Retry from failed step is
    the documented way on.
    """
    assert _PARKED_ON_MONTY_1_6["checkpoint"].startswith("1.6.0:")
    assert _handler._RUNTIME != "1.6.0"

    result = await segment(_PARKED_ON_MONTY_1_6["code"], resume=_resume_parked_on_monty_1_6())

    assert isinstance(result, Failed)
    assert result.error.code == "PYTHON_CHECKPOINT_INVALID"
    assert result.error.bypassable is False
    assert result.error.message == (
        "The checkpoint was saved by another interpreter version. Use Retry from failed step."
    )


async def test_the_monty_1_6_snapshot_itself_loads_so_the_refusal_is_the_platforms():
    """Monty reads the older dump; refusing it is a deliberate cutover, not a crash.

    A step paused across the upgrade must not continue on a different interpreter,
    so the version check runs before the bytes ever reach Monty.
    """
    runtime, raw = _handler._decode(_PARKED_ON_MONTY_1_6["checkpoint"])
    assert runtime == "1.6.0"
    async with AsyncMonty() as monty, monty.checkout() as session:
        progress = await session.load_snapshot(raw, print_callback=lambda _s, _t: None)
    assert progress.function_name == "echo"
    assert progress.kwargs == {"message": "first"}


@pytest.mark.security
async def test_a_rollback_refuses_a_script_parked_on_the_newer_monty(
    monkeypatch: pytest.MonkeyPatch,
):
    """Monty 1.6.0 cannot read a 1.7.0 dump, so a rolled-back deployment refuses it first."""
    code = _PARKED_ON_MONTY_1_6["code"]
    parked = await segment(code)
    assert isinstance(parked, ScriptActionRequest)
    assert parked.checkpoint.startswith(f"{_handler._RUNTIME}:")
    monkeypatch.setattr(_handler, "_RUNTIME", "1.6.0")

    result = await segment(
        code,
        resume=ScriptResume(
            index=0,
            alias="echo",
            stdout="",
            output={"message": "first"},
            checkpoint=parked.checkpoint,
        ),
    )

    assert isinstance(result, Failed)
    assert result.error.code == "PYTHON_CHECKPOINT_INVALID"
    assert "another interpreter version" in result.error.message


async def test_call_limit_stops_before_the_next_action(monkeypatch):
    monkeypatch.setattr(_handler, "MAX_ACTION_CALLS", 0)
    result = await segment("echo()")
    assert isinstance(result, Failed)
    assert result.error.code == "PYTHON_ACTION_LIMIT"


async def test_overlarge_snapshot_stops_before_dispatch(monkeypatch):
    monkeypatch.setattr(_handler, "_MAX_SNAPSHOT", 10)
    result = await segment("echo()")
    assert isinstance(result, Failed)
    assert result.error.code == "PYTHON_CHECKPOINT_TOO_LARGE"


async def test_compressed_call_keeps_resolved_tool_arguments():
    config = PythonActionsConfig(
        code="page = 'row' * 200000\nmcp__tools__echo(message=page[:3])",
        resolved_tools={
            "mcp__tools__echo": {
                "type": "mcp.call",
                "config": {"connection_id": str(uuid4()), "tool": "echo"},
            }
        },
    )
    with patch.object(
        context, "current", return_value=Mock(node_run_id=uuid4(), script_resume=None)
    ):
        call = await _handler.handle(config, PythonSimpleInput(args={}))
    assert isinstance(call, ScriptActionRequest)
    assert ":z1:" in call.checkpoint
    assert call.inputs == {"arguments": {"message": "row"}}


async def test_next_page_restores_a_large_live_page_once():
    code = """
page = echo(skip=0)
first = page['records'][0]['fields']['body']
page = echo(skip=len(page['records']))
[first[-5:], page['records'][0]['fields']['body']]
"""
    first = await segment(code)
    assert isinstance(first, ScriptActionRequest)
    assert first.inputs == {"skip": 0}
    records = [{"fields": {"body": "sample message " * 480 + str(i)}} for i in range(100)]
    second = await segment(
        code,
        resume=ScriptResume(
            checkpoint=first.checkpoint,
            index=0,
            alias="echo",
            stdout="",
            output={"records": records},
        ),
    )
    assert isinstance(second, ScriptActionRequest)
    assert second.inputs == {"skip": 100}
    assert second.index == 1
    assert ":z1:" in second.checkpoint
    final = await segment(
        code,
        resume=ScriptResume(
            checkpoint=second.checkpoint,
            index=1,
            alias="echo",
            stdout="",
            output={"records": [{"fields": {"body": "last"}}]},
        ),
    )
    assert isinstance(final, Completed)
    assert final.output.result == ["age 0", "last"]


@pytest.mark.parametrize("damage", ["truncated", "trailing", "invalid", "overflow", "digest"])
async def test_invalid_compressed_state_never_invokes_an_action(monkeypatch, damage: str):
    raw = b"state" * 100
    packed = zlib.compress(raw)
    digest = hashlib.sha256(raw).hexdigest()
    if damage == "truncated":
        packed = packed[:-1]
    elif damage == "trailing":
        packed += b"extra"
    elif damage == "invalid":
        packed = b"broken"
    elif damage == "overflow":
        monkeypatch.setattr(_handler, "_MAX_RAW_SNAPSHOT", len(raw) - 1)
    else:
        digest = "0" * 64
    checkpoint = f"{_handler._RUNTIME}:{digest}:z1:{base64.b64encode(packed).decode('ascii')}"
    response = await segment(
        "echo()",
        resume=ScriptResume(checkpoint=checkpoint, index=0, alias="echo", stdout="", output={}),
    )
    assert isinstance(response, Failed)
    assert response.error.code == "PYTHON_CHECKPOINT_INVALID"
    assert not response.error.bypassable


async def test_padding_does_not_allow_an_extra_stored_byte(monkeypatch):
    monkeypatch.setattr(_handler, "_MAX_SNAPSHOT", 2)
    with pytest.raises(ValueError, match="Oversized"):
        _handler._decode("runtime:digest:YWJj")


async def test_excessive_raw_state_fails_before_dispatch(monkeypatch):
    monkeypatch.setattr(_handler, "_MAX_RAW_SNAPSHOT", 1)
    result = await segment("echo()")
    assert isinstance(result, Failed)
    assert result.error.code == "PYTHON_CHECKPOINT_TOO_LARGE"
    assert "page" in result.error.message


async def test_no_script_fails_cleanly():
    result = await _handler.handle(None, None)
    assert isinstance(result, Failed)
    assert result.error.code == "PYTHON_NOT_CONFIGURED"


@pytest.mark.parametrize("restoring", [False, True], ids=["new-segment", "at-checkpoint"])
async def test_a_worker_that_exits_without_an_answer_is_a_sandbox_failure(monkeypatch, restoring):
    binary = shutil.which("false")
    if not binary:
        pytest.skip("Needs a worker process that immediately exits")
    code = "echo(message='hello')['echoed']" if restoring else "'hello'"
    saved = None
    if restoring:
        request = await segment(code)
        assert isinstance(request, ScriptActionRequest)
        saved = ScriptResume(
            index=request.index,
            alias=request.alias,
            checkpoint=request.checkpoint,
            stdout=request.stdout,
            output={"echoed": "hello"},
        )
    with monkeypatch.context() as unavailable:
        unavailable.setattr(_handler, "AsyncMonty", partial(AsyncMonty, binary_path=binary))
        outcome = await segment(code, resume=saved)
    assert isinstance(outcome, Failed)
    assert outcome.error.code == "PYTHON_SANDBOX_FAILED"
    assert outcome.error.retryable
    retried = await segment(code, resume=saved)
    assert isinstance(retried, Completed)
    assert retried.output.result == "hello"


async def test_a_script_can_handle_ordinary_monty_refusals():
    answer = await segment(
        "try:\n missing_name\nexcept NameError:\n pass\n"
        "try:\n open('/forbidden')\nexcept Exception:\n pass\n42"
    )
    assert isinstance(answer, Completed)
    assert answer.output.result == 42


@pytest.mark.parametrize(
    ("code", "error"),
    [
        ("echo(message='x' * 1000)", "PYTHON_ACTION_INPUT_TOO_LARGE"),
        ("'x' * 1000", "NODE_OUTPUT_TOO_LARGE"),
    ],
)
async def test_oversized_inline_values_fail_before_handoff(monkeypatch, code: str, error: str):
    monkeypatch.setattr(_handler.settings, "WORKFLOW_NODE_MAX_OUTPUT_BYTES", 500)
    result = await segment(code)
    assert isinstance(result, Failed)
    assert result.error.code == error


async def test_a_pending_parallel_future_is_not_dispatched():
    session = AsyncMock(spec=AsyncMontySession)
    future = Mock(spec=AsyncFutureSnapshot)
    session.feed_start = AsyncMock(return_value=future)
    result = await _handler._segment(
        session, PythonActionsConfig(code="42"), PythonSimpleInput(), None
    )
    assert isinstance(result, Failed)
    assert result.error.code == "PYTHON_ACTION_ASYNC"
    future.resume_auto.assert_not_called()
