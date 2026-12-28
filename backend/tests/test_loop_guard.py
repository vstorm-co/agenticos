"""Tool-call loops are warned about, then stopped, and say why (#2086, #3571).

The model is scripted, so whether it looped - and what it was told - is exactly
what the run did.
"""

from collections.abc import AsyncIterator
from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from pydantic_ai import Agent, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    OperatorSource,
    OperatorText,
    TextPart,
    ToolCallPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage
from pydantic_ai_harness.detect_loops import LoopNudgePart

from app.agents.deps import AgentDeps
from app.agents.loop_guard import LoopGuard, LoopSnapshot, ToolLoopStopped
from app.agents.spec import LoopGuardSpec

pytestmark = pytest.mark.anyio


def _guard(repeats: int = 3, cycles: int = 3, *, within_response: bool = False) -> LoopGuard:
    return LoopGuard.for_spec(
        LoopGuardSpec(repeats=repeats, cycles=cycles, within_response=within_response)
    )


def _nudges(messages: list[ModelMessage]) -> list[LoopNudgePart]:
    return [
        part
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, LoopNudgePart)
    ]


def _warned(messages: list[ModelMessage]) -> bool:
    """Whether the request carries the warning, however the SDK hands it over."""
    return any(
        "change your approach" in str(getattr(part, "content", "")).lower()
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
    )


def _looping_model(seen: list[list[ModelMessage]], *, changes_after_warning: bool):
    """A model that calls `search` with the same query until told to stop."""

    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        seen.append(messages)
        if _warned(messages) and changes_after_warning:
            return ModelResponse(parts=[TextPart("I could not find it; here is what I have.")])
        return ModelResponse(parts=[ToolCallPart("search", {"q": "secret customer name"})])

    return respond


def _agent(
    model: FunctionModel, guard: LoopGuard | None = None, *extra: AbstractCapability[AgentDeps]
) -> Agent[AgentDeps, str]:
    agent = Agent[AgentDeps, str](model, capabilities=[*extra, guard or _guard()])

    @agent.tool_plain
    def search(q: str) -> str:
        return "nothing found"

    @agent.tool_plain
    def poll(job: str, n: int = 0) -> str:
        return f"progress {n}"

    @agent.tool_plain
    def read(page: str) -> str:
        return f"content of {page}"

    return agent


class TestThresholdMapping:
    @pytest.mark.parametrize("repeats", [2, 4, 10])
    @pytest.mark.parametrize("cycles", [2, 3])
    def test_the_spec_maps_onto_the_detector(self, repeats: int, cycles: int) -> None:
        guard = _guard(repeats, cycles)
        assert guard.repeated_result_threshold == repeats
        assert guard.repeated_call_threshold == 3 * repeats
        assert guard.alternating_calls_threshold == cycles
        assert guard.window == max(10, 3 * repeats, 2 * cycles)

    @pytest.mark.parametrize("repeats", [2, 20])
    @pytest.mark.parametrize("cycles", [2, 10])
    def test_no_allowed_spec_value_is_refused_by_the_detector(
        self, repeats: int, cycles: int
    ) -> None:
        assert _guard(repeats, cycles).window >= 2

    def test_in_response_detectors_follow_the_switch(self) -> None:
        off, on = _guard(), _guard(10, 3, within_response=True)
        assert off.stream_detector is None
        assert off.repeated_parallel_call_threshold is None
        assert on.stream_detector is not None
        assert on.repeated_parallel_call_threshold is not None


async def test_a_looping_run_is_warned_then_stopped_and_says_why() -> None:
    seen: list[list[ModelMessage]] = []
    agent = _agent(FunctionModel(_looping_model(seen, changes_after_warning=False)))

    with pytest.raises(ToolLoopStopped) as stopped:
        await agent.run("find the customer", deps=AgentDeps())

    message = str(stopped.value)
    assert "`search`" in message
    assert "after it was told it was looping" in message
    # Tool names, never the arguments: they may carry what the agent read.
    assert "secret customer name" not in message
    # Warned on the fourth request, after three identical calls; three more
    # after the warning, and the seventh request is never sent.
    assert len(seen) == 6


async def test_a_stuck_read_warns_at_four_and_stops_at_eight() -> None:
    seen: list[list[ModelMessage]] = []
    agent = _agent(FunctionModel(_looping_model(seen, changes_after_warning=False)), _guard(4, 3))

    with pytest.raises(ToolLoopStopped):
        await agent.run("go", deps=AgentDeps())

    warned_on = [index + 1 for index, messages in enumerate(seen) if _warned(messages)]
    assert warned_on[0] == 5
    assert len(seen) == 8


async def test_a_progressing_poll_is_warned_later_than_a_stuck_read() -> None:
    seen: list[list[ModelMessage]] = []

    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        seen.append(messages)
        # Same call, a different result each time: progress, not a stuck read.
        return ModelResponse(parts=[ToolCallPart("poll", {"job": "j"})])

    calls = 0

    agent = Agent[AgentDeps, str](FunctionModel(respond), capabilities=[_guard(4, 3)])

    @agent.tool_plain
    def poll(job: str) -> str:
        nonlocal calls
        calls += 1
        return f"progress {calls}"

    with pytest.raises(ToolLoopStopped):
        await agent.run("go", deps=AgentDeps())

    first_warning = next(index + 1 for index, messages in enumerate(seen) if _warned(messages))
    assert first_warning > 5
    assert first_warning == 13


async def test_a_two_call_alternation_is_warned_at_six_calls() -> None:
    seen: list[list[ModelMessage]] = []
    turn = 0

    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        nonlocal turn
        seen.append(messages)
        turn += 1
        page = "a" if turn % 2 else "b"
        return ModelResponse(parts=[ToolCallPart("read", {"page": page})])

    agent = _agent(FunctionModel(respond), _guard(10, 3))
    with pytest.raises(ToolLoopStopped):
        await agent.run("go", deps=AgentDeps())

    assert next(index + 1 for index, messages in enumerate(seen) if _warned(messages)) == 7


async def test_a_run_that_changes_approach_after_the_warning_finishes() -> None:
    seen: list[list[ModelMessage]] = []
    agent = _agent(FunctionModel(_looping_model(seen, changes_after_warning=True)))

    result = await agent.run("find the customer", deps=AgentDeps())

    assert result.output.startswith("I could not find it")


class TestTheNudge:
    async def test_it_is_stored_once_with_request_scope_and_not_resent(self) -> None:
        seen: list[list[ModelMessage]] = []
        agent = _agent(FunctionModel(_looping_model(seen, changes_after_warning=True)))

        result = await agent.run("find the customer", deps=AgentDeps())

        (nudge,) = _nudges(result.all_messages())
        assert nudge.scope == "request"
        assert nudge.tool_names == ("search",)
        # Sent on the request that was warned, and on no later one.
        carrying = [index for index, messages in enumerate(seen) if _warned(messages)]
        assert carrying == [3]
        assert "secret customer name" not in str(nudge.content)

    async def test_it_survives_a_compaction_to_the_last_two_messages(self) -> None:
        class KeepsTheLastTwo(AbstractCapability[AgentDeps]):
            async def before_model_request(self, ctx, request_context):
                messages = request_context.messages
                return replace(
                    request_context, messages=messages[-2:] if len(messages) > 2 else messages
                )

        seen: list[list[ModelMessage]] = []
        agent = _agent(
            FunctionModel(_looping_model(seen, changes_after_warning=True)),
            None,
            KeepsTheLastTwo(),
        )

        result = await agent.run("find the customer", deps=AgentDeps())

        assert result.output.startswith("I could not find it")

    async def test_a_provider_resume_turn_gets_no_nudge(self) -> None:
        resumed = MagicMock(messages=[ModelResponse(parts=[TextPart("partial")])])
        ctx = MagicMock(messages=resumed.messages)
        guard = await _guard().for_run(_run_context([]))
        handler = guard.action
        assert callable(handler)
        loop = MagicMock(tool_names=("search",), message="m", pattern="repeated_call")
        handler(ctx, loop)
        ctx.enqueue.assert_not_called()


def _run_context(messages: list[ModelMessage]) -> RunContext[AgentDeps]:
    """A hand-built run context holding run state, as a real run's does."""
    return RunContext(
        deps=AgentDeps(), model=TestModel(), usage=RunUsage(), messages=messages
    ).with_capability_state()


class TestALoopSeenOnAProviderResumeTurn:
    @staticmethod
    def _ctx(
        guard: LoopGuard, base: RunContext[AgentDeps], messages: list[ModelMessage]
    ) -> RunContext[AgentDeps]:
        # A direct hook call needs the same capability attribution as dispatch, and
        # the run's own state, which the detector keeps across requests.
        return replace(base, messages=messages)._attributed_to(guard)

    async def test_it_is_met_again_on_the_next_real_request(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The detector counts a loop as acted on; the turn that cannot show it must not spend it."""
        queued: list[object] = []
        monkeypatch.setattr(RunContext, "enqueue", lambda self, part, **_: queued.append(part))
        base = _run_context([])
        guard = await _guard(repeats=2).for_run(base)
        for index in range(6):
            await guard.after_model_request(
                self._ctx(guard, base, []),
                request_context=MagicMock(),
                response=ModelResponse(
                    parts=[ToolCallPart("search", {"q": "x"}, tool_call_id=f"c{index}")]
                ),
            )
        suspended: list[ModelMessage] = [ModelResponse(parts=[TextPart("partial")])]

        await guard.before_model_request(
            self._ctx(guard, base, suspended), MagicMock(messages=suspended)
        )
        assert queued == [] and guard.snapshot().warned is False

        real: list[ModelMessage] = [ModelRequest(parts=[])]
        await guard.before_model_request(self._ctx(guard, base, real), MagicMock(messages=real))

        assert len(queued) == 1 and guard.snapshot().warned is True


async def test_a_stop_message_never_carries_argument_values() -> None:
    seen: list[list[ModelMessage]] = []
    agent = _agent(FunctionModel(_looping_model(seen, changes_after_warning=False)))
    with pytest.raises(ToolLoopStopped) as stopped:
        await agent.run("find", deps=AgentDeps())
    assert "customer" not in str(stopped.value)


class TestFreshPerRun:
    async def test_one_agent_run_twice_stops_both_looping_runs(self) -> None:
        seen: list[list[ModelMessage]] = []
        agent = _agent(FunctionModel(_looping_model(seen, changes_after_warning=False)))
        for _ in range(2):
            seen.clear()
            with pytest.raises(ToolLoopStopped):
                await agent.run("find", deps=AgentDeps())
            assert len(seen) == 6

    async def test_two_short_runs_never_warn(self) -> None:
        """Two runs of two identical calls are not one run of four."""
        seen: list[list[ModelMessage]] = []

        def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            seen.append(messages)
            calls = sum(
                isinstance(part, ToolCallPart)
                for message in messages
                if isinstance(message, ModelResponse)
                for part in message.parts
            )
            if calls < 2:
                return ModelResponse(parts=[ToolCallPart("search", {"q": "same"})])
            return ModelResponse(parts=[TextPart("done")])

        agent = _agent(FunctionModel(respond), _guard(3, 3))
        await agent.run("first", deps=AgentDeps())
        await agent.run("second", deps=AgentDeps())

        assert not any(_warned(messages) for messages in seen)

    async def test_the_handler_and_the_detector_state_are_new_objects(self) -> None:
        guard = _guard()
        first = await guard.for_run(_run_context([]))
        second = await guard.for_run(_run_context([]))
        assert first.action is not second.action
        assert first.action is not guard.action
        assert first._held is not second._held


async def test_a_loop_is_seen_even_when_compaction_cut_the_history() -> None:
    """A summarising or sliding compaction runs first and removes the very
    responses a loop is made of, so the guard keeps the calls itself."""

    class _KeepsTheLastTwo(AbstractCapability[AgentDeps]):
        async def before_model_request(self, ctx, request_context):
            messages = request_context.messages
            return replace(
                request_context, messages=messages[-2:] if len(messages) > 2 else messages
            )

    seen: list[list[ModelMessage]] = []
    agent = _agent(
        FunctionModel(_looping_model(seen, changes_after_warning=False)),
        None,
        _KeepsTheLastTwo(),
    )

    with pytest.raises(ToolLoopStopped):
        await agent.run("find the customer", deps=AgentDeps())


class TestWithinResponse:
    @staticmethod
    def _model(seen: list[list[ModelMessage]]):
        def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            seen.append(messages)
            # Six identical calls in one response: a loop inside the response.
            return ModelResponse(
                parts=[ToolCallPart("search", {"q": "x"}, tool_call_id=f"c{n}") for n in range(6)]
            )

        return respond

    async def test_off_it_is_not_detected(self) -> None:
        seen: list[list[ModelMessage]] = []

        def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            seen.append(messages)
            if len(seen) > 1:
                return ModelResponse(parts=[TextPart("done")])
            return ModelResponse(
                parts=[ToolCallPart("search", {"q": "x"}, tool_call_id=f"c{n}") for n in range(6)]
            )

        agent = _agent(FunctionModel(respond), _guard(10, 3, within_response=False))
        result = await agent.run("go", deps=AgentDeps())
        assert result.output == "done"
        assert not _nudges(result.all_messages())

    async def test_on_the_first_loop_retries_and_counts_as_the_warning(self) -> None:
        seen: list[list[ModelMessage]] = []
        agent = _agent(FunctionModel(self._model(seen)), _guard(10, 3, within_response=True))

        with pytest.raises(ToolLoopStopped):
            await agent.run("go", deps=AgentDeps())

        # The first loop retried the same request; the next stopped the run.
        assert len(seen) == 2
        assert _warned(seen[1])

    async def test_a_run_that_keeps_looping_in_its_response_is_stopped_not_exhausted(
        self,
    ) -> None:
        seen: list[list[ModelMessage]] = []
        agent = _agent(FunctionModel(self._model(seen)), _guard(10, 3, within_response=True))
        with pytest.raises(ToolLoopStopped) as stopped:
            await agent.run("go", deps=AgentDeps())
        assert "`search`" in str(stopped.value)


async def test_the_streamed_path_behaves_the_same() -> None:
    seen: list[list[ModelMessage]] = []

    async def stream(
        messages: list[ModelMessage], _info: AgentInfo
    ) -> AsyncIterator[DeltaToolCalls]:
        seen.append(messages)
        yield {0: DeltaToolCall(name="search", json_args='{"q": "secret"}', tool_call_id="x")}

    agent = _agent(FunctionModel(stream_function=stream), _guard(3, 3))

    with pytest.raises(ToolLoopStopped) as stopped:
        async with agent.iter("go", deps=AgentDeps()) as run:
            async for node in run:
                if Agent.is_model_request_node(node):
                    async with node.stream(run.ctx) as events:
                        async for _ in events:
                            pass

    assert "secret" not in str(stopped.value)
    assert len(seen) == 6


class TestSnapshot:
    async def _run_to_warning(self) -> LoopGuard:
        seen: list[list[ModelMessage]] = []

        guard = _guard(3, 3)
        live: list[LoopGuard] = []
        original = guard.for_run

        async def capture(ctx):
            instance = await original(ctx)
            live.append(instance)
            return instance

        object.__setattr__(guard, "for_run", capture)
        agent = _agent(FunctionModel(_looping_model(seen, changes_after_warning=True)), guard)
        await agent.run("go", deps=AgentDeps())
        return live[0]

    async def test_it_round_trips_as_json(self) -> None:
        live = await self._run_to_warning()
        snapshot = live.snapshot()
        assert snapshot.warned is True
        restored = LoopSnapshot.model_validate_json(snapshot.model_dump_json())
        assert restored == snapshot

    async def test_a_restored_instance_stops_on_the_next_loop_after_a_carried_warning(
        self,
    ) -> None:
        live = await self._run_to_warning()
        snapshot = live.snapshot()
        source = LoopGuard.for_spec(
            LoopGuardSpec(repeats=3, cycles=3), resume_from=lambda ctx: snapshot
        )
        seen: list[list[ModelMessage]] = []
        agent = _agent(FunctionModel(_looping_model(seen, changes_after_warning=False)), source)

        with pytest.raises(ToolLoopStopped):
            await agent.run("go", deps=AgentDeps())

        # No second warning: the carried one counts, so the first new loop stops it.
        assert not any(_warned(messages) for messages in seen)

    async def test_a_fresh_run_without_a_snapshot_starts_empty(self) -> None:
        run = await _guard().for_run(_run_context([]))
        assert run.snapshot().warned is False
        assert run.snapshot().steps == ()

    def test_the_private_fields_it_reads_still_have_their_shape(self) -> None:
        """`LoopGuard` seeds and reads the harness's per-run record, which is private."""
        from pydantic_ai_harness.detect_loops import _capability as harness

        assert LoopGuard._record.factory is harness._Record
        record = harness._Record()
        assert record.steps == []
        assert record.counted_steps == 0
        assert record.results_pending is False
        step_fields = {"timestamp", "calls", "text"}
        call_fields = {"tool_name", "tool_call_id", "fingerprint", "result"}
        assert set(harness._Step.__dataclass_fields__) == step_fields
        assert set(harness._Call.__dataclass_fields__) == call_fields


def test_the_stored_nudge_reads_back_from_history() -> None:
    nudge = LoopNudgePart(
        content=OperatorText("Change your approach."),
        source=OperatorSource(),
        pattern="repeated_call",
        tool_names=("search",),
        scope="request",
    )
    stored = ModelMessagesTypeAdapter.dump_json([ModelRequest(parts=[nudge])])
    (restored,) = ModelMessagesTypeAdapter.validate_json(stored)
    assert isinstance(restored, ModelRequest)
    assert isinstance(restored.parts[0], LoopNudgePart)
    assert restored.parts[0].scope == "request"
