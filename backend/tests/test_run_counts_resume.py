"""A run's limits hold across an approval: the counts travel with the park.

A resumed run is a fresh run, so every count it keeps - steps, tool calls, a tool's
budget, the loop detector's window - began again from nothing after each approval.
These tests park a real agent, store its state as the platform does (JSON), and
continue it the way the runner does: through `PreparedRun`, with the carried counts
on the deps. What is read back is what the continuation did.
"""

import uuid
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import MagicMock

import pytest
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved
from pydantic_ai.usage import RunUsage, UsageLimits
from pydantic_ai_harness.wrap_up_at_limits import WrapUpAtLimits
from subagents_pydantic_ai.types import TaskHandle

from app.agents.approval import ApprovalGranted
from app.agents.capabilities.subagents._capability import _LazyAgent
from app.agents.deps import AgentDeps
from app.agents.factory import build_agent
from app.agents.loop_guard import ToolLoopStopped
from app.agents.run_counts import (
    RUN_COUNTS_RESOURCE,
    CarriedRunCounts,
    LiveRunCounts,
    LoopSnapshot,
    ToolBudgetCounts,
    carried_usage,
    forces_final_answer,
    merge_usage,
)
from app.agents.spec import AgentSpec, CapabilityBindingSpec, LoopGuardSpec
from app.agents.subagent_runtime import (
    DelegationSpend,
    DelegationStash,
    ParkedDelegation,
    ResumedDelegation,
)
from app.services.agent_runner import (
    AgentRunnerService,
    ApprovalChannel,
    DelegationFrame,
    PausedRunState,
    PreparedRun,
    _classify_output,
    _delegation_frames,
    _partial_reason,
    _resume_plan,
)
from tests.test_agent_runner import TestLiveQuestionContinuation as _Continuation
from tests.test_approval_gate import _model_spec
from tests.test_run_limits import CAP, _registered, ran
from tests.test_subagents_capability import _idle_journal, a_delegate

pytestmark = pytest.mark.anyio

__all__ = ["_registered"]


@dataclass
class Script:
    """One model across every segment of a run: its calls, and how often it was asked."""

    calls: list[tuple[str, str]]
    requests: int = 0
    made: int = 0
    seen: list[list[ModelMessage]] = field(default_factory=list)

    def then(self, *calls: tuple[str, str]) -> Script:
        self.calls = list(calls)
        return self

    @property
    def model(self) -> FunctionModel:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            self.requests += 1
            self.seen.append(messages)
            if (info.model_settings or {}).get("tool_choice") == "none" or not self.calls:
                return ModelResponse(parts=[TextPart("Here is what I have.")])
            tool, argument = self.calls.pop(0)
            self.made += 1
            name = {"lookup": "q", "send": "to"}[tool]
            return ModelResponse(
                parts=[ToolCallPart(tool, {name: argument}, tool_call_id=f"call-{self.made}")]
            )

        return FunctionModel(respond)


def _calls(tool: str, count: int, *, same: bool = False, start: int = 0) -> list[tuple[str, str]]:
    return [(tool, "same" if same else f"x{start + index}") for index in range(count)]


def _spec(
    *,
    steps: int = 20,
    limits: dict[str, Any] | None = None,
    loop: LoopGuardSpec | None = None,
) -> AgentSpec:
    bindings = [CapabilityBindingSpec(id=CAP, tool_approval={"send": "required"})]
    if limits is not None:
        bindings.append(CapabilityBindingSpec(id="run_limits", config=limits))
    return AgentSpec(
        name="Counted", max_steps=steps, capabilities=bindings, loop_guard=loop or LoopGuardSpec()
    )


def _prepared(
    spec: AgentSpec, *, carried: CarriedRunCounts | None, decided: dict[str, str] | None = None
) -> PreparedRun:
    """A real agent, built as the runner builds one, wrapped in a real `PreparedRun`."""
    stash = DelegationStash()
    channel = ApprovalChannel(
        organization_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        decided={
            call: ApprovalGranted(tool_args={"to": arg}) for call, arg in (decided or {}).items()
        },
    )
    built = build_agent(
        spec,
        _model_spec(),
        organization_id=uuid.uuid4(),
        run_id=channel.run_id,
        request_approval=channel,
        resources={RUN_COUNTS_RESOURCE: stash.live},
    )
    built.deps.carried_counts = carried
    return PreparedRun(
        run=MagicMock(id=channel.run_id, channel_identity_id=None),
        agent=built.agent,
        spec=spec,
        built=built,
        approvals=channel,
        stash=stash,
    )


@dataclass
class Segment:
    result: Any
    prepared: PreparedRun

    @property
    def state(self) -> PausedRunState:
        """What the runner stores on the parked run, through JSON as it is."""
        _, _, _, paused = _classify_output(
            self.result,
            parked=self.prepared.checkpointed_approvals(),
            live=self.prepared.stash.live,
        )
        assert paused is not None
        return PausedRunState.model_validate_json(paused.model_dump_json())


async def _segment(
    spec: AgentSpec,
    script: Script,
    *,
    after: Segment | None = None,
    approving: dict[str, str] | None = None,
    carry: bool = True,
    streamed: bool = False,
    tool_calls_limit: int | None = None,
) -> Segment:
    carried = after.state.run_counts if after is not None and carry else None
    prepared = _prepared(spec, carried=carried, decided=approving)
    if tool_calls_limit is not None:
        prepared.built.usage_limits = UsageLimits(
            request_limit=prepared.built.usage_limits.request_limit,
            tool_calls_limit=tool_calls_limit,
        )
    history = None if after is None else after.result.all_messages()
    results = (
        None
        if not approving
        else DeferredToolResults(
            approvals={
                call: ToolApproved(override_args={"to": arg}) for call, arg in approving.items()
            }
        )
    )
    with prepared.agent.override(model=script.model):
        if streamed:
            async with prepared.iterate(
                None if after else "go", message_history=history, deferred_tool_results=results
            ) as run:
                async for _ in run:
                    pass
            result = run.result
        else:
            result = await prepared.execute(
                None if after else "go", message_history=history, deferred_tool_results=results
            )
    return Segment(result, prepared)


class TestWhatAParkRecords:
    async def test_the_steps_and_tool_calls_so_far_are_stored(self) -> None:
        parked = await _segment(_spec(), Script([*_calls("lookup", 2), ("send", "x")]))

        assert isinstance(parked.result.output, DeferredToolRequests)
        counts = parked.state.run_counts
        assert counts is not None
        assert (counts.requests, counts.tool_calls) == (3, 2)

    async def test_a_tool_budget_and_a_loop_window_are_stored_with_them(self) -> None:
        parked = await _segment(
            _spec(limits={"per_tool": {"lookup": 5}}),
            Script([*_calls("lookup", 2, same=True), ("send", "x")]),
        )

        counts = parked.state.run_counts
        assert counts is not None
        assert counts.tool_budgets is not None
        # The parked call keeps its slot, and the two that ran are counted.
        assert counts.tool_budgets.calls == {"lookup": 2, "send": 1}
        assert counts.loop is not None and len(counts.loop.steps) == 3

    async def test_an_older_payload_carries_nothing_and_stores_no_key(self) -> None:
        state = PausedRunState.model_validate({"messages": [], "tool_call_ids": {}})

        assert state.run_counts is None
        assert "run_counts" not in state.model_dump(mode="json")

    async def test_an_older_delegation_frame_carries_nothing(self) -> None:
        frame = DelegationFrame.model_validate(
            {"tool_call_id": "c", "task_id": "t", "subagent": "researcher"}
        )

        assert frame.run_counts is None
        assert "run_counts" not in frame.model_dump(mode="json")


class TestStepsAcrossAResume:
    @pytest.mark.parametrize("streamed", [False, True])
    async def test_a_limit_of_six_stops_at_six_across_a_resume(self, streamed: bool) -> None:
        spec = _spec(steps=6)
        script = Script([*_calls("lookup", 1), ("send", "x")])
        parked = await _segment(spec, script)
        before = script.requests
        assert before == 2

        script.then(*_calls("lookup", 20, start=10))
        with pytest.raises(UsageLimitExceeded):
            await _segment(spec, script, after=parked, approving={"call-2": "x"}, streamed=streamed)

        # Six requests in all: two before the park, four after it - not six more.
        assert script.requests - before == 4

    async def test_without_the_carried_counts_the_limit_would_restart(self) -> None:
        """What the counts are for: the same resume, with nothing carried, gets six more."""
        spec = _spec(steps=6)
        script = Script([*_calls("lookup", 1), ("send", "x")])
        parked = await _segment(spec, script)
        before = script.requests

        script.then(*_calls("lookup", 20, start=10))
        with pytest.raises(UsageLimitExceeded):
            await _segment(spec, script, after=parked, approving={"call-2": "x"}, carry=False)

        assert script.requests - before == 6

    async def test_two_resumes_in_a_row_keep_counting(self) -> None:
        spec = _spec(steps=6)
        script = Script([*_calls("lookup", 1), ("send", "a")])
        first = await _segment(spec, script)
        script.then(("send", "b"))
        second = await _segment(spec, script, after=first, approving={"call-2": "a"})
        assert isinstance(second.result.output, DeferredToolRequests)
        counts = second.state.run_counts
        assert counts is not None and counts.requests == 3

        before = script.requests
        script.then(*_calls("lookup", 20, start=10))
        with pytest.raises(UsageLimitExceeded):
            await _segment(spec, script, after=second, approving={"call-3": "b"})

        assert script.requests - before == 3

    async def test_only_what_this_run_spent_is_billed(self) -> None:
        """Money comes from the ledger: a seeded request count is not a second bill."""
        spec = _spec(steps=6)
        script = Script([*_calls("lookup", 1), ("send", "x")])
        parked = await _segment(spec, script)
        script.then(("lookup", "z"))

        resumed = await _segment(spec, script, after=parked, approving={"call-2": "x"})

        assert resumed.prepared.built.ledger.total_usd == 0
        assert len(resumed.prepared.built.ledger.entries) == 2


class TestToolBudgetsAcrossAResume:
    @pytest.mark.security
    async def test_a_budget_of_four_refuses_the_fifth_call(self) -> None:
        ran.clear()
        spec = _spec(limits={"per_tool": {"lookup": 4}})
        script = Script([*_calls("lookup", 3), ("send", "x")])
        parked = await _segment(spec, script)

        script.then(*_calls("lookup", 2, start=10))
        resumed = await _segment(spec, script, after=parked, approving={"call-4": "x"})

        assert [call for call in ran if call[0] == "lookup"] == [
            ("lookup", "x0"),
            ("lookup", "x1"),
            ("lookup", "x2"),
            ("lookup", "x10"),
        ]
        refusals = [
            str(part.content)
            for message in resumed.result.new_messages()
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        assert "4 of 4 `lookup` calls used; no more are allowed in this run." in refusals

    @pytest.mark.security
    async def test_the_approved_call_runs_though_the_budget_is_spent(self) -> None:
        ran.clear()
        spec = _spec(limits={"per_tool": {"send": 1}})
        script = Script([("send", "x")])
        parked = await _segment(spec, script)

        script.then(("send", "y"))
        resumed = await _segment(spec, script, after=parked, approving={"call-1": "x"})

        assert ran == [("send", "x")]
        assert resumed.result.output == "Here is what I have."


class TestTheLoopAcrossAResume:
    async def test_a_second_loop_after_a_warning_stops_instead_of_warning_again(self) -> None:
        spec = _spec(loop=LoopGuardSpec(repeats=3, cycles=3))
        script = Script([*_calls("lookup", 3, same=True), ("send", "x")])
        parked = await _segment(spec, script)
        counts = parked.state.run_counts
        assert counts is not None and counts.loop is not None and counts.loop.warned

        before = script.requests
        script.then(*_calls("lookup", 30, same=True))
        with pytest.raises(ToolLoopStopped):
            await _segment(spec, script, after=parked, approving={"call-4": "x"})
        carried = script.requests - before

        script.then(*_calls("lookup", 30, same=True))
        before = script.requests
        with pytest.raises(ToolLoopStopped):
            await _segment(spec, script, after=parked, approving={"call-4": "x"}, carry=False)

        assert carried < script.requests - before


class TestTheLastStepParks:
    async def test_the_approved_tool_runs_once_and_the_run_answers_partial(self) -> None:
        """An agent with no run limits parks on its final step: it is not stranded."""
        ran.clear()
        spec = _spec(steps=2)
        script = Script([("lookup", "a"), ("send", "x")])
        parked = await _segment(spec, script)
        counts = parked.state.run_counts
        assert counts is not None and counts.requests == 2
        before = script.requests

        resumed = await _segment(spec, script, after=parked, approving={"call-2": "x"})

        assert resumed.result.output == "Here is what I have."
        assert ran == [("lookup", "a"), ("send", "x")]
        assert script.requests - before == 1
        assert _partial_reason(resumed.result) is not None
        assert resumed.result.usage.requests == 2

    async def test_the_forced_answer_is_recorded_as_the_request_limit(self) -> None:
        from app.db.models.agent_run import PartialReason

        spec = _spec(steps=2)
        script = Script([("lookup", "a"), ("send", "x")])
        parked = await _segment(spec, script)

        resumed = await _segment(spec, script, after=parked, approving={"call-2": "x"})

        assert _partial_reason(resumed.result) is PartialReason.REQUEST_LIMIT

    async def test_a_run_with_room_left_is_not_forced(self) -> None:
        spec = _spec(steps=5)
        script = Script([("lookup", "a"), ("send", "x")])
        parked = await _segment(spec, script)
        script.then(*_calls("lookup", 1, start=5))

        resumed = await _segment(spec, script, after=parked, approving={"call-2": "x"})

        assert _partial_reason(resumed.result) is None


class TestTheLastToolCallParks:
    async def test_the_approved_tool_runs_and_the_run_answers_partial_at_the_tool_call_limit(
        self,
    ) -> None:
        from app.db.models.agent_run import PartialReason

        ran.clear()
        spec = _spec(steps=20)
        script = Script([*_calls("lookup", 2), ("send", "x")])
        parked = await _segment(spec, script, tool_calls_limit=3)
        counts = parked.state.run_counts
        # The parked call is not counted until it runs, and it takes the last slot.
        assert counts is not None and counts.tool_calls == 2
        script.then(*_calls("lookup", 5, start=10))
        before = script.requests

        resumed = await _segment(
            spec, script, after=parked, approving={"call-3": "x"}, tool_calls_limit=3
        )

        assert resumed.result.output == "Here is what I have."
        assert ("send", "x") in ran
        assert script.requests - before == 1
        assert _partial_reason(resumed.result) is PartialReason.TOOL_CALLS_LIMIT


class TestTheCarriedUsage:
    def test_a_resume_starts_from_what_was_counted(self) -> None:
        usage = carried_usage(
            CarriedRunCounts(requests=4, tool_calls=3), request_limit=10, tool_calls_limit=None
        )

        assert usage is not None and (usage.requests, usage.tool_calls) == (4, 3)

    def test_nothing_carried_seeds_nothing(self) -> None:
        assert carried_usage(None, request_limit=10, tool_calls_limit=None) is None

    def test_a_run_with_no_request_left_is_given_one(self) -> None:
        carried = CarriedRunCounts(requests=6, tool_calls=2)

        assert forces_final_answer(carried, request_limit=6, tool_calls_limit=None) is True
        usage = carried_usage(carried, request_limit=6, tool_calls_limit=None)
        assert usage is not None and usage.requests == 5

    def test_a_run_whose_approved_call_takes_the_last_tool_slot_is_forced(self) -> None:
        carried = CarriedRunCounts(requests=3, tool_calls=3)

        assert forces_final_answer(carried, request_limit=20, tool_calls_limit=4) is True
        usage = carried_usage(carried, request_limit=20, tool_calls_limit=4)
        # The approved call needs the slot the park left, so nothing is taken back.
        assert usage is not None and (usage.requests, usage.tool_calls) == (3, 3)

    def test_a_run_with_tool_calls_to_spare_is_not_forced(self) -> None:
        carried = CarriedRunCounts(requests=3, tool_calls=2)

        assert forces_final_answer(carried, request_limit=20, tool_calls_limit=4) is False

    def test_a_run_with_room_or_no_limit_is_not_forced(self) -> None:
        carried = CarriedRunCounts(requests=5)

        assert forces_final_answer(carried, request_limit=6, tool_calls_limit=None) is False
        assert forces_final_answer(carried, request_limit=None, tool_calls_limit=None) is False
        assert forces_final_answer(None, request_limit=6, tool_calls_limit=None) is False

    def test_a_callers_own_usage_is_never_lowered_or_replaced(self) -> None:
        own = RunUsage(requests=5, tool_calls=1)

        merged = merge_usage(own, RunUsage(requests=3, tool_calls=4))

        assert merged is own and (own.requests, own.tool_calls) == (5, 4)

    def test_with_none_of_its_own_the_carried_usage_is_used(self) -> None:
        carried = RunUsage(requests=3)

        assert merge_usage(None, carried) is carried
        assert merge_usage(RunUsage(requests=2), None) is not None


class TestTheLiveCounts:
    class _Guard:
        def snapshot(self) -> LoopSnapshot:
            return LoopSnapshot(steps=(), counted_steps=0, results_pending=False, warned=True)

    class _Budgets:
        def snapshot(self) -> ToolBudgetCounts:
            return ToolBudgetCounts(calls={"lookup": 2})

    def test_each_run_reads_back_its_own_state(self) -> None:
        live = LiveRunCounts()
        live.add_loop("one", self._Guard())
        live.add_budgets("one", self._Budgets())

        mine = live.snapshot("one", RunUsage(requests=2, tool_calls=1))
        other = live.snapshot("two", RunUsage(requests=7))

        assert mine is not None and mine.loop is not None and mine.loop.warned
        assert mine.tool_budgets == ToolBudgetCounts(calls={"lookup": 2})
        assert (mine.requests, mine.tool_calls) == (2, 1)
        assert other == CarriedRunCounts(requests=7)

    def test_an_unknown_usage_is_nothing_to_carry(self) -> None:
        assert LiveRunCounts().snapshot("one", None) is None


def _parked(*, tool_call_id: str, run_counts: CarriedRunCounts | None, messages: bool = True):
    return ParkedDelegation(
        tool_call_id=tool_call_id,
        task_id=f"{tool_call_id}-task",
        parent_task_id=None,
        subagent="researcher",
        agent_id=uuid.uuid4(),
        agent_version_id=uuid.uuid4(),
        child_run_id="child-run",
        messages=[{"kind": "request", "parts": []}] if messages else [],
        spent=DelegationSpend(),
        started_at=None,
        run_counts=run_counts,
    )


class TestADelegateKeepsItsOwnCounts:
    def test_a_frame_carries_its_delegates_counts_to_the_plan(self) -> None:
        mine = CarriedRunCounts(requests=4, tool_calls=2)
        (frame,) = _delegation_frames([_parked(tool_call_id="task-1", run_counts=mine)], {})
        state = PausedRunState.model_validate_json(
            PausedRunState(messages=[], tool_call_ids={}, delegations=[frame]).model_dump_json()
        )

        plan = _resume_plan(state, {})

        assert plan.delegations["task-1"].run_counts == mine

    def test_a_frame_with_no_place_kept_carries_nothing(self) -> None:
        mine = CarriedRunCounts(requests=4)
        (frame,) = _delegation_frames(
            [_parked(tool_call_id="task-1", run_counts=mine, messages=False)], {}
        )
        state = PausedRunState(messages=[], tool_call_ids={}, delegations=[frame])

        assert "task-1" not in _resume_plan(state, {}).delegations

    async def test_a_suspended_delegate_leaves_its_own_counts(self) -> None:
        journal = _idle_journal(a_delegate())
        handle = TaskHandle(
            task_id="4f2a1b8c",
            subagent_name="researcher",
            description="find it",
            usage=RunUsage(requests=5, tool_calls=3),
            run_id="child-run",
        )
        journal.tasks.handles[handle.task_id] = handle
        delegation = journal.begin(
            delegate=journal.runtime.named("researcher"),
            name="researcher",
            prompt="x",
            tool_args={},
            tool_call_id="the-task-call",
        )
        delegation.task_id = handle.task_id
        guard = TestTheLiveCounts._Guard()
        journal.runtime.stash.live.add_loop("child-run", guard)

        journal.park(delegation)

        (parked,) = journal.runtime.stash.parked
        assert parked.run_counts is not None
        assert (parked.run_counts.requests, parked.run_counts.tool_calls) == (5, 3)
        assert parked.run_counts.loop is not None and parked.run_counts.loop.warned

    async def test_a_delegate_whose_usage_was_not_recorded_carries_nothing(self) -> None:
        journal = _idle_journal(a_delegate())
        handle = TaskHandle(task_id="4f2a1b8c", subagent_name="researcher", description="find it")
        journal.tasks.handles[handle.task_id] = handle
        delegation = journal.begin(
            delegate=journal.runtime.named("researcher"),
            name="researcher",
            prompt="x",
            tool_args={},
            tool_call_id="the-task-call",
        )
        delegation.task_id = handle.task_id

        journal.park(delegation)

        (parked,) = journal.runtime.stash.parked
        assert parked.run_counts is None

    def _resumed(self, counts: CarriedRunCounts | None) -> ResumedDelegation:
        return ResumedDelegation(
            task_id="t", messages=[], results=DeferredToolResults(), run_counts=counts
        )

    def test_the_delegate_is_continued_on_its_counts(self) -> None:
        carried = CarriedRunCounts(requests=3, tool_calls=1)
        kwargs = {"deps": AgentDeps(), "usage_limits": UsageLimits(request_limit=8)}

        out = _LazyAgent._continuing(kwargs, self._resumed(carried))

        assert (out["usage"].requests, out["usage"].tool_calls) == (3, 1)
        assert out["deps"].carried_counts == carried
        assert not out.get("capabilities")

    def test_a_usage_the_retry_path_already_holds_is_not_overwritten(self) -> None:
        own = RunUsage(requests=6, tool_calls=0)
        kwargs = {"deps": AgentDeps(), "usage": own, "usage_limits": UsageLimits(request_limit=9)}

        out = _LazyAgent._continuing(
            kwargs, self._resumed(CarriedRunCounts(requests=3, tool_calls=2))
        )

        assert out["usage"] is own and (own.requests, own.tool_calls) == (6, 2)

    def test_a_delegate_with_no_request_left_is_forced_to_answer(self) -> None:
        kwargs = {"deps": AgentDeps(), "usage_limits": UsageLimits(request_limit=4)}

        out = _LazyAgent._continuing(kwargs, self._resumed(CarriedRunCounts(requests=4)))

        assert out["usage"].requests == 3
        assert any(isinstance(item, WrapUpAtLimits) for item in out["capabilities"])

    def test_a_delegate_with_nothing_carried_runs_as_it_did(self) -> None:
        kwargs = {"deps": AgentDeps()}

        out = _LazyAgent._continuing(kwargs, self._resumed(None))

        assert "usage" not in out and out["deps"].carried_counts is None


class TestTheResumeCarriesTheState:
    continuation = _Continuation.continuation

    async def test_the_run_is_given_its_parked_counts(self, continuation) -> None:
        service, ctx, run, prepared, _assemble = continuation
        counts = CarriedRunCounts(requests=3, tool_calls=1)
        run.paused_state["run_counts"] = counts.model_dump(mode="json")

        await service.resume(ctx, run.id)

        assert prepared.built.deps.carried_counts == counts

    async def test_an_older_parked_run_is_given_nothing(self, continuation) -> None:
        service, ctx, run, prepared, _assemble = continuation

        await service.resume(ctx, run.id)

        assert prepared.built.deps.carried_counts is None


class TestThroughTheRunnersOwnPath:
    """The same park and resume, driven the way each surface drives it.

    The segments above call `PreparedRun` directly, which is below the wiring that
    decides what a park stores. These go through `AgentRunnerService._run` and
    `ChatAgentRunner.run`, and read what each hands `finish`.
    """

    @staticmethod
    def _open(prepared: PreparedRun) -> PreparedRun:
        prepared.run.conversation_id = None
        return prepared

    async def _batch(
        self,
        spec: AgentSpec,
        script: Script,
        *,
        parked: PausedRunState | None = None,
        approving: dict[str, str] | None = None,
    ) -> PausedRunState | None:
        from unittest.mock import AsyncMock, patch

        from pydantic_ai.messages import ModelMessagesTypeAdapter

        service = AgentRunnerService(MagicMock(commit=AsyncMock()))
        prepared = self._open(
            _prepared(
                spec, carried=None if parked is None else parked.run_counts, decided=approving
            )
        )
        history = (
            None if parked is None else ModelMessagesTypeAdapter.validate_python(parked.messages)
        )
        results = (
            None
            if not approving
            else DeferredToolResults(
                approvals={
                    call: ToolApproved(override_args={"to": arg}) for call, arg in approving.items()
                }
            )
        )
        with (
            prepared.agent.override(model=script.model),
            patch.object(service, "finish", new=AsyncMock()) as finish,
            patch.object(service.transcript, "record", new=AsyncMock()),
            patch("app.services.agent_runner.change_feed.publish_run", new=AsyncMock()),
            patch("app.services.agent_runner.run_heartbeat"),
        ):
            await service._run(
                prepared,
                user_prompt=None if parked else "go",
                said=None,
                message_history=history,
                deferred_tool_results=results,
            )
        paused = finish.await_args.kwargs["paused_state"]
        return (
            None if paused is None else PausedRunState.model_validate_json(paused.model_dump_json())
        )

    async def test_the_batch_runner_stores_the_counts_and_the_resume_keeps_them(self) -> None:
        spec = _spec(steps=6)
        script = Script([*_calls("lookup", 1), ("send", "x")])
        parked = await self._batch(spec, script)
        assert parked is not None and parked.run_counts is not None
        assert parked.run_counts.requests == 2
        before = script.requests

        script.then(*_calls("lookup", 20, start=10))
        with pytest.raises(UsageLimitExceeded):
            await self._batch(spec, script, parked=parked, approving={"call-2": "x"})

        assert script.requests - before == 4

    async def test_the_chat_runner_stores_the_counts_and_the_resume_keeps_them(self) -> None:
        from tests.test_agent_chat import _db as chat_db
        from tests.test_agent_chat import _run, _runner

        spec = _spec(steps=6)
        script = Script([*_calls("lookup", 1), ("send", "x")])
        prepared = self._open(_prepared(spec, carried=None))
        pydantic_agent = prepared.built.agent
        prepared.agent = MagicMock(id=uuid.uuid4())

        with _runner(prepared) as runner, pydantic_agent.override(model=script.model):
            await _run(chat_db(), stream=_drain)
        paused = runner.finish.call_args.kwargs["paused_state"]
        parked = PausedRunState.model_validate_json(paused.model_dump_json())
        assert parked.run_counts is not None and parked.run_counts.requests == 2
        before = script.requests

        script.then(*_calls("lookup", 20, start=10))
        with pytest.raises(UsageLimitExceeded):
            await self._batch(spec, script, parked=parked, approving={"call-2": "x"})

        assert script.requests - before == 4


async def _drain(run: Any) -> None:
    async for _ in run:
        pass
