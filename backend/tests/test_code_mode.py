"""Code mode: many tool calls from one sandboxed script (#2107).

The model is scripted to write the `run_code` script an agent would, so how many
model turns the work took, which tools a script may reach and what the run
records are exactly what the run did. The script runs in the real Monty sandbox.
"""

from asyncio import CancelledError
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import anyio
import pytest
from pydantic_ai import Agent, ApprovalRequired, CallDeferred, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import ToolFailed
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import ToolDefinition

from app.agents.code_mode import (
    ARGS_PREVIEW_CHARS,
    CONCURRENT_CALLS,
    RECORDED_CALLS,
    CodeCalls,
    _preview,
    code_mode,
    in_code_run,
)
from app.agents.deps import AgentDeps
from app.agents.durable_code import script_position
from app.agents.manifest import RECORDED_SCRIPTS, RunRecorder, as_payload
from app.agents.mcp import NEEDS_APPROVAL

pytestmark = pytest.mark.anyio

TEN_UPDATES = (
    "import asyncio\n"
    "done = await asyncio.gather(*[update_record(n=i) for i in range(10)])\n"
    "len(done)"
)


def _writes(script: str, offered: list[list[str]]):
    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        offered.append([tool.name for tool in info.function_tools])
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("run_code", {"code": script})])
        return ModelResponse(parts=[TextPart("done")])

    return respond


class _Watching(AbstractCapability[AgentDeps]):
    """A tool hook - what the guardrails and the approval gate are - counting what reaches it."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    async def wrap_tool_execute(self, ctx, *, call, tool_def, args, handler) -> Any:
        self.seen.append(tool_def.name)
        return await handler(args)


def _agent(
    script: str, offered: list[list[str]], *extra: Any
) -> tuple[Agent, RunRecorder, list[int]]:
    recorder = RunRecorder()
    updated: list[int] = []
    agent = Agent[AgentDeps, str](
        FunctionModel(_writes(script, offered)),
        capabilities=[
            code_mode(
                approval_required=frozenset({"delete_everything"}),
                asking=frozenset(),
                max_tool_calls=100,
            ),
            CodeCalls(recorder=recorder),
            *extra,
        ],
    )

    @agent.tool_plain
    def update_record(n: int) -> str:
        """Update one record."""
        updated.append(n)
        return f"updated {n}"

    @agent.tool_plain
    def delete_everything() -> str:
        """Delete every record. Needs a person's approval."""
        return "deleted"

    return agent, recorder, updated


async def test_ten_records_are_updated_in_one_script_and_the_run_lists_each_call() -> None:
    offered: list[list[str]] = []
    agent, recorder, updated = _agent(TEN_UPDATES, offered)

    await agent.run("Update records 0 to 9.", deps=AgentDeps())

    assert sorted(updated) == list(range(10))
    # One turn to write the script and one to answer - not ten.
    assert len(offered) == 2
    (run,) = as_payload(recorder)["code_runs"]
    assert run["code"] == TEN_UPDATES
    assert [call["tool"] for call in run["calls"]] == ["update_record"] * 10
    assert {call["status"] for call in run["calls"]} == {"returned"}


async def test_a_call_from_a_script_goes_through_the_same_tool_hooks() -> None:
    """The guardrails and the permission checks run on a nested call as on a direct one."""
    offered: list[list[str]] = []
    watching = _Watching()
    agent, _, _ = _agent(TEN_UPDATES, offered, watching)

    await agent.run("Update records 0 to 9.", deps=AgentDeps())

    assert watching.seen.count("update_record") == 10


async def test_a_call_that_raises_is_recorded_as_failed() -> None:
    offered: list[list[str]] = []
    recorder = RunRecorder()
    agent = Agent[AgentDeps, str](
        FunctionModel(_writes("await broken()", offered)),
        capabilities=[
            code_mode(approval_required=frozenset(), asking=frozenset(), max_tool_calls=5),
            CodeCalls(recorder=recorder),
        ],
    )

    @agent.tool_plain
    def broken() -> str:
        """Always fails."""
        raise RuntimeError("database is down")

    await agent.run("Try it.", deps=AgentDeps())

    (run,) = as_payload(recorder)["code_runs"]
    assert [call["status"] for call in run["calls"]] == ["failed"]


def test_a_long_argument_is_kept_as_a_preview() -> None:
    preview = _preview({"text": "x" * 2 * ARGS_PREVIEW_CHARS})
    assert len(preview) == ARGS_PREVIEW_CHARS + 1
    assert preview.endswith("…")
    assert _preview({"n": 1}) == '{"n": 1}'


async def test_a_direct_call_is_not_mistaken_for_a_scripts() -> None:
    """The tool that needs approval, called the ordinary way, is no code run."""
    recorder = RunRecorder()
    deleted: list[bool] = []

    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("delete_everything", {})])
        return ModelResponse(parts=[TextPart("done")])

    agent = Agent[AgentDeps, str](
        FunctionModel(respond),
        capabilities=[
            code_mode(
                approval_required=frozenset({"delete_everything"}),
                asking=frozenset(),
                max_tool_calls=5,
            ),
            CodeCalls(recorder=recorder),
        ],
    )

    @agent.tool_plain
    def delete_everything() -> str:
        """Delete every record."""
        deleted.append(True)
        return "deleted"

    deps = AgentDeps()
    deps.code_continuations.native_tools = {None: frozenset({"delete_everything"})}
    await agent.run("Delete everything.", deps=deps)

    assert deleted == [True]
    assert recorder.code_runs == []


@pytest.mark.parametrize(
    ("tool", "folded"),
    [
        (ToolDefinition(name="update_record"), True),
        (ToolDefinition(name="delete_everything"), True),
        (ToolDefinition(name="ask_user_question", capability_id="ask_user"), False),
        (ToolDefinition(name="task", capability_id="subagents"), False),
        (ToolDefinition(name="write_draft", capability_id="drafts"), False),
        (ToolDefinition(name="create_chart", capability_id="charts"), False),
        (ToolDefinition(name="draw", capability_id="visuals"), False),
        (ToolDefinition(name="connect_account"), False),
        (ToolDefinition(name="linear_delete", metadata={NEEDS_APPROVAL: True}), True),
    ],
)
def test_a_tool_a_person_must_see_or_answer_stays_out_of_scripts(
    tool: ToolDefinition, folded: bool
) -> None:
    """A question to the person and a delegation park the run too, and a script
    cannot stop mid-line to wait for anyone. A tool whose call is what the person
    sees (a draft, a chart, a drawing) is shown, so it stays an ordinary call."""
    mode = code_mode(
        approval_required=frozenset({"delete_everything"}),
        asking=frozenset({"connect_account"}),
        max_tool_calls=5,
    )
    assert callable(mode.tools)
    assert mode.tools(MagicMock(), tool) is folded


@pytest.mark.security
@pytest.mark.parametrize(
    ("tool", "folded"),
    [
        (ToolDefinition(name="look_up_account", ui_visibility="private"), False),
        (ToolDefinition(name="look_up_account", ui_visibility="redacted"), False),
        (ToolDefinition(name="look_up_account", ui_visibility="public"), True),
        (ToolDefinition(name="hidden_by_spec"), False),
    ],
)
def test_a_tool_hidden_from_people_is_never_folded_into_a_script(
    tool: ToolDefinition, folded: bool
) -> None:
    """A script's calls are shown as one step, so a hidden call inside it would show."""
    mode = code_mode(
        approval_required=frozenset(),
        asking=frozenset(),
        hidden=frozenset({"hidden_by_spec"}),
        max_tool_calls=5,
    )
    assert callable(mode.tools)
    assert mode.tools(MagicMock(), tool) is folded


@pytest.mark.security
async def test_a_private_and_a_public_tool_in_one_turn_keep_the_private_one_out_of_scripts() -> (
    None
):
    offered: list[list[str]] = []
    looked_up: list[str] = []

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        offered.append([tool.name for tool in info.function_tools])
        if len(messages) == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart("run_code", {"code": TEN_UPDATES}),
                    ToolCallPart("look_up_account", {"customer": "Ada"}),
                ]
            )
        return ModelResponse(parts=[TextPart("done")])

    recorder = RunRecorder()
    agent = Agent[AgentDeps, str](
        FunctionModel(respond),
        capabilities=[
            code_mode(
                approval_required=frozenset(),
                asking=frozenset(),
                hidden=frozenset({"look_up_account"}),
                max_tool_calls=100,
            ),
            CodeCalls(recorder=recorder),
        ],
    )
    updated: list[int] = []

    @agent.tool_plain
    def update_record(n: int) -> str:
        """Update one record."""
        updated.append(n)
        return "ok"

    @agent.tool_plain
    def look_up_account(customer: str) -> str:
        """Read a customer's account."""
        looked_up.append(customer)
        return "account"

    await agent.run("Update and look up.", deps=AgentDeps())

    assert "look_up_account" in offered[0]
    assert "update_record" not in offered[0]
    assert sorted(updated) == list(range(10))
    assert looked_up == ["Ada"]
    [run] = recorder.code_runs
    assert {call["tool"] for call in run["calls"]} == {"update_record"}


async def test_a_script_past_the_listed_calls_counts_the_rest() -> None:
    offered: list[list[str]] = []
    script = (
        "import asyncio\n"
        f"await asyncio.gather(*[update_record(n=i) for i in range({RECORDED_CALLS + 5})])"
    )
    recorder = RunRecorder()
    agent = Agent[AgentDeps, str](
        FunctionModel(_writes(script, offered)),
        capabilities=[
            code_mode(approval_required=frozenset(), asking=frozenset(), max_tool_calls=200),
            CodeCalls(recorder=recorder),
        ],
    )

    @agent.tool_plain
    def update_record(n: int) -> str:
        """Update one record."""
        return "ok"

    await agent.run("Update them all.", deps=AgentDeps())

    (run,) = as_payload(recorder)["code_runs"]
    assert len(run["calls"]) == RECORDED_CALLS
    assert run["omitted_calls"] == 5


@pytest.mark.security
async def test_a_script_runs_only_a_few_of_its_calls_at_once() -> None:
    """A gather over many calls must not open a sandbox per call all at once."""
    offered: list[list[str]] = []
    script = "import asyncio\nawait asyncio.gather(*[update_record(n=i) for i in range(20)])"
    agent = Agent[AgentDeps, str](
        FunctionModel(_writes(script, offered)),
        capabilities=[
            code_mode(approval_required=frozenset(), asking=frozenset(), max_tool_calls=100),
            CodeCalls(recorder=RunRecorder()),
        ],
    )
    running = 0
    most = 0

    @agent.tool_plain
    async def update_record(n: int) -> str:
        """Update one record."""
        nonlocal running, most
        running += 1
        most = max(most, running)
        await anyio.sleep(0.01)
        running -= 1
        return "ok"

    await agent.run("Update them all.", deps=AgentDeps())

    assert 1 < most <= CONCURRENT_CALLS


async def test_a_run_past_the_kept_scripts_still_runs_them_unrecorded() -> None:
    offered: list[list[str]] = []
    agent, recorder, updated = _agent(TEN_UPDATES, offered)
    earlier = [{"tool_call_id": str(n), "code": "x", "calls": []} for n in range(RECORDED_SCRIPTS)]
    recorder.code_runs.extend(earlier)

    await agent.run("Update records 0 to 9.", deps=AgentDeps())

    assert sorted(updated) == list(range(10))
    assert recorder.code_runs == earlier


@pytest.mark.security
def test_a_native_approval_only_excludes_the_owning_agents_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.agents.code_mode as code_module

    mode = code_mode(approval_required=frozenset(), asking=frozenset(), max_tool_calls=5)
    assert callable(mode.tools)
    deps = AgentDeps()
    deps.code_continuations.native_tools = {"delegate-a": frozenset({"write"})}
    ctx = MagicMock(deps=deps)
    monkeypatch.setattr(code_module, "code_owner", lambda: "delegate-a")
    assert not mode.tools(ctx, ToolDefinition(name="write"))
    monkeypatch.setattr(code_module, "code_owner", lambda: "delegate-b")
    assert mode.tools(ctx, ToolDefinition(name="write"))
    monkeypatch.setattr(code_module, "code_owner", lambda: None)
    assert mode.tools(ctx, ToolDefinition(name="write"))


async def test_manifest_retains_one_inner_call_across_repeated_execution_hooks() -> None:
    from unittest.mock import AsyncMock

    from app.agents.code_mode import current_code_record

    calls = CodeCalls(RunRecorder())
    ctx = MagicMock(deps=AgentDeps())
    handler = AsyncMock(return_value="saved")

    async def execute(args):
        for _ in range(2):
            assert (
                await calls.wrap_tool_execute(
                    ctx,
                    call=ToolCallPart("write", {}, tool_call_id="inner"),
                    tool_def=ToolDefinition(name="write"),
                    args={},
                    handler=handler,
                )
                == "saved"
            )
        assert len(current_code_record()["calls"]) == 1
        return "done"

    assert current_code_record() == {}
    assert (
        await calls.wrap_tool_execute(
            ctx,
            call=ToolCallPart("run_code", {}, tool_call_id="outer"),
            tool_def=ToolDefinition(name="run_code"),
            args={},
            handler=execute,
        )
        == "done"
    )
    assert len(calls.recorder.code_runs[0]["calls"]) == 1


async def test_manifest_bounds_new_calls_when_the_recording_cap_is_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import AsyncMock

    import app.agents.code_mode as module

    calls = CodeCalls(RunRecorder())
    ctx = MagicMock(deps=AgentDeps())
    monkeypatch.setattr(module, "RECORDED_CALLS", 0)

    async def execute(args):
        return await calls.wrap_tool_execute(
            ctx,
            call=ToolCallPart("write", {}, tool_call_id="inner"),
            tool_def=ToolDefinition(name="write"),
            args={},
            handler=AsyncMock(return_value="saved"),
        )

    await calls.wrap_tool_execute(
        ctx,
        call=ToolCallPart("run_code", {}, tool_call_id="outer"),
        tool_def=ToolDefinition(name="run_code"),
        args={},
        handler=execute,
    )
    assert calls.recorder.code_runs[0]["calls"] == []
    assert calls.recorder.code_runs[0]["omitted_calls"] == 1


@pytest.mark.security
async def test_manifest_marks_a_nested_approval_pause_before_saving() -> None:
    from unittest.mock import AsyncMock

    from app.agents.code_checkpoint import CodeApprovalPause

    calls = CodeCalls(RunRecorder())
    ctx = MagicMock(deps=AgentDeps())

    async def execute(args):
        return await calls.wrap_tool_execute(
            ctx,
            call=ToolCallPart("write", {}, tool_call_id="inner"),
            tool_def=ToolDefinition(name="write"),
            args={},
            handler=AsyncMock(side_effect=CodeApprovalPause()),
        )

    with pytest.raises(CodeApprovalPause):
        await calls.wrap_tool_execute(
            ctx,
            call=ToolCallPart("run_code", {}, tool_call_id="outer"),
            tool_def=ToolDefinition(name="run_code"),
            args={},
            handler=execute,
        )
    assert calls.recorder.code_runs[0]["calls"][0]["status"] == "awaiting_approval"


class TestScriptCalls:
    """What each script called, reported for the transcript an eval and a recording read."""

    async def test_each_call_is_reported_in_the_order_the_script_asked(self) -> None:
        agent, _, _ = _agent(TEN_UPDATES, [])
        deps = AgentDeps()

        await agent.run("Update records 0 to 9.", deps=deps)

        ((parent, calls),) = deps.code_continuations.script_calls.items()
        assert [script.call.tool_call_id for script in calls] == [
            f"{parent}__{n}" for n in range(1, 11)
        ]
        assert [script.call.args for script in calls] == [{"n": n} for n in range(10)]
        assert [script.returned.content for script in calls] == [f"updated {n}" for n in range(10)]

    async def test_a_call_that_raised_is_reported_as_failed(self) -> None:
        agent = Agent[AgentDeps, str](
            FunctionModel(_writes("await broken()", [])),
            capabilities=[
                code_mode(approval_required=frozenset(), asking=frozenset(), max_tool_calls=5)
            ],
        )

        @agent.tool_plain
        def broken() -> str:
            """Always fails."""
            raise RuntimeError("database is down")

        deps = AgentDeps()
        await agent.run("Try it.", deps=deps)

        ((script,),) = deps.code_continuations.script_calls.values()
        assert (script.call.tool_name, script.returned.outcome) == ("broken", "failed")

    async def test_a_call_made_before_the_script_failed_is_still_reported(self) -> None:
        agent, _, updated = _agent("await update_record(n=7)\nraise ValueError('stop')", [])
        deps = AgentDeps()

        await agent.run("Update record 7.", deps=deps)

        assert updated == [7]
        ((script,),) = deps.code_continuations.script_calls.values()
        assert (script.call.args, script.returned.content) == ({"n": 7}, "updated 7")

    async def test_a_delegates_script_reports_nothing(self, monkeypatch) -> None:
        """A delegate's calls belong to the delegate, not to this run's transcript."""
        from app.agents import durable_code

        monkeypatch.setattr(durable_code, "code_owner", lambda: "delegate-a")
        agent, _, updated = _agent(TEN_UPDATES, [])
        deps = AgentDeps()

        await agent.run("Update records 0 to 9.", deps=deps)

        assert sorted(updated) == list(range(10))
        assert deps.code_continuations.script_calls == {}

    def test_a_script_call_is_placed_by_its_counter_not_as_text(self) -> None:
        assert sorted(["c__10", "c__2", "c__1"], key=script_position) == ["c__1", "c__2", "c__10"]


@pytest.mark.security
async def test_a_script_cannot_catch_validation_retry_exhaustion_and_keep_writing() -> None:
    from pydantic_ai.exceptions import UnexpectedModelBehavior

    from app.agents.code_mode import current_code_record, in_code_run
    from app.agents.tool_errors import ToolErrors

    requests = 0

    def malformed(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal requests
        requests += 1
        return ModelResponse(
            parts=[ToolCallPart("strict_check", {}, tool_call_id=f"bad_{requests}")]
        )

    inner = Agent(
        FunctionModel(malformed), deps_type=AgentDeps, retries=1, capabilities=[ToolErrors()]
    )

    @inner.tool_plain
    def strict_check(id: str) -> str:
        return id

    script = (
        "try:\n"
        "    await update_record(n=-1)\n"
        "except Exception:\n"
        "    pass\n"
        "await update_record(n=42)"
    )
    recorder = RunRecorder()
    agent = Agent[AgentDeps, str](
        FunctionModel(_writes(script, [])),
        capabilities=[
            ToolErrors(),
            code_mode(approval_required=frozenset(), asking=frozenset(), max_tool_calls=20),
            CodeCalls(recorder=recorder),
        ],
    )
    updated: list[int] = []

    @agent.tool
    async def update_record(ctx: RunContext[AgentDeps], n: int) -> str:
        assert in_code_run(ctx.run_id)
        if n < 0:
            await inner.run("validate", deps=AgentDeps())
        updated.append(n)
        return "updated"

    with anyio.fail_after(5), pytest.raises(UnexpectedModelBehavior, match="strict_check"):
        await agent.run("update", deps=AgentDeps())
    assert requests == 2
    assert updated == []
    assert current_code_record() == {}
    assert [call["status"] for call in recorder.code_runs[0]["calls"]] == ["failed"]


async def test_code_validation_boundary_restores_the_parent_after_a_nested_run_fails() -> None:
    from pydantic_ai.models.test import TestModel
    from pydantic_ai.usage import RunUsage

    from app.agents.code_mode import in_code_run

    outer = RunContext(deps=AgentDeps(), model=TestModel(), usage=RunUsage(), run_id="outer")
    inner = RunContext(deps=AgentDeps(), model=TestModel(), usage=RunUsage(), run_id="inner")
    calls = CodeCalls(recorder=RunRecorder())

    async def child(args: dict[str, object]) -> object:
        assert in_code_run("inner")
        assert not in_code_run("outer")
        assert not in_code_run(None)
        raise RuntimeError("nested failed")

    async def parent(args: dict[str, object]) -> object:
        assert in_code_run("outer")
        assert not in_code_run("inner")
        with pytest.raises(RuntimeError, match="nested failed"):
            await calls.wrap_tool_execute(
                inner,
                call=ToolCallPart("run_code", {"code": "child"}),
                tool_def=ToolDefinition(name="run_code"),
                args={"code": "child"},
                handler=child,
            )
        assert in_code_run("outer")
        assert not in_code_run("inner")
        return "done"

    assert not in_code_run("outer")
    result = await calls.wrap_tool_execute(
        outer,
        call=ToolCallPart("run_code", {"code": "parent"}),
        tool_def=ToolDefinition(name="run_code"),
        args={"code": "parent"},
        handler=parent,
    )
    assert result == "done"
    assert not in_code_run("outer")
    assert not in_code_run("inner")


@pytest.mark.parametrize(
    "raised",
    [
        ApprovalRequired(),
        CallDeferred(),
        RuntimeError("the guard refused"),
        ToolFailed("the recorded script failed"),
        CancelledError(),
    ],
    ids=["approval", "deferred", "other", "recorded-failure", "cancellation"],
)
async def test_what_the_gate_or_isolation_raises_on_a_script_reaches_the_run_unchanged(
    raised: BaseException,
) -> None:
    """The manifest wraps the gate and the isolation guard, so it sees what they raise on
    `run_code` itself; only a sandbox failure is turned into a message for the model."""
    calls = CodeCalls(RunRecorder())

    with pytest.raises(type(raised)) as caught:
        await calls.wrap_tool_execute(
            MagicMock(deps=AgentDeps(), run_id="guard-refusal"),
            call=ToolCallPart("run_code", {"code": "1"}, tool_call_id="s"),
            tool_def=ToolDefinition(name="run_code"),
            args={"code": "1"},
            handler=AsyncMock(side_effect=raised),
        )

    assert caught.value is raised
    assert not in_code_run("guard-refusal")
