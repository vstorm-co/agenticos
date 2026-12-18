"""The Pydantic AI Harness `SubAgents` pilot: which runs it takes, and that it behaves like the library.

One delegation engine is piloted behind `HARNESS_SUBAGENTS_PILOT`, for a run whose only
delegate is one pinned, published, read-only agent delegated to synchronously. Everything
else stays on subagents-pydantic-ai, and a parked run resumes on the engine it parked on.
"""

import base64
import json
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, ClassVar, Literal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from pydantic_ai import Agent
from pydantic_ai import Agent as PydanticAgent
from pydantic_ai.agent import WrapperAgent
from pydantic_ai.exceptions import ApprovalRequired, UsageLimitExceeded
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai_harness.sub_agents import SubAgent, SubAgents
from subagents_pydantic_ai import TaskHandle, TaskManager

from app.agents.capabilities.approval import ApprovalGranted, ApprovalPending, ApprovalRequest
from app.agents.capabilities.budget import SpendLedger
from app.agents.capabilities.subagents import TASK_TOOL, SubagentsConfig
from app.agents.capabilities.subagents._harness import (
    HARNESS_STATE_MAX_BYTES,
    HarnessDelegation,
    PausedStateStore,
    _TaskShaped,
)
from app.agents.capabilities.subagents._journal import DelegationJournal
from app.agents.deps import AgentDeps
from app.agents.spec import AgentSpec, CapabilityBindingSpec, OrgMcpServerRef
from app.agents.subagent_events import SubagentEvent
from app.agents.subagent_runtime import (
    DelegationEngine,
    DelegationStash,
    ResolvedSubagent,
    SubagentRuntime,
)
from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.db.models.agent_run import RunSurface
from app.services import agent_runner
from app.services.agent_runner import (
    AgentRunnerService,
    PausedRunState,
    RunSegment,
    _delegation_engine,
    _delegation_frames,
    _harness_eligible,
    _reads_only,
    _resume_plan,
)
from tests.test_agent_runner import _ctx, _db, _parked_run, _prepared
from tests.test_subagents_capability import (
    _SECRET,
    ENTRY,
    Recorder,
    Sink,
    a_capability,
    a_context,
    a_delegate,
    a_runtime,
    answering,
    crashing,
    delegating_to,
    looping,
    one_tool_call,
)


def _unbuilt() -> Agent[Any, Any]:
    raise AssertionError("eligibility never builds the delegate")


_DELEGATE = ResolvedSubagent(
    name="researcher",
    description="Looks things up.",
    build=_unbuilt,
    agent_id=uuid4(),
    agent_version_id=uuid4(),
    read_only=True,
)


def _pinned(**overrides: Any) -> ResolvedSubagent:
    return replace(_DELEGATE, **overrides)


def _reader(*capability_ids: str) -> AgentSpec:
    return AgentSpec(
        name="Researcher",
        capabilities=[CapabilityBindingSpec(id=capability_id) for capability_id in capability_ids],
    )


class TestWhichDelegatesReadOnly:
    def test_a_delegate_with_only_reading_tools_reads_only(self) -> None:
        assert _reads_only(_reader("knowledge", "web_fetch"), "none", mcp_tools=False)

    def test_a_delegate_with_no_tools_at_all_reads_only(self) -> None:
        assert _reads_only(_reader(), "none", mcp_tools=False)

    @pytest.mark.parametrize("capability_id", ["artifacts", "sandbox", "browser_use"])
    def test_one_writing_capability_disqualifies_it(self, capability_id: str) -> None:
        assert not _reads_only(_reader("knowledge", capability_id), "none", mcp_tools=False)

    def test_a_disabled_writing_capability_does_not_count(self) -> None:
        spec = AgentSpec(
            name="Researcher",
            capabilities=[
                CapabilityBindingSpec(id="knowledge"),
                CapabilityBindingSpec(id="artifacts", enabled=False),
            ],
        )
        assert _reads_only(spec, "none", mcp_tools=False)

    def test_an_mcp_server_disqualifies_it(self) -> None:
        spec = _reader("knowledge").model_copy(
            update={"mcp_servers": [OrgMcpServerRef(connection_id=uuid4())]}
        )
        assert not _reads_only(spec, "none", mcp_tools=False)

    def test_mcp_tools_resolved_for_it_disqualify_it(self) -> None:
        assert not _reads_only(_reader("knowledge"), "none", mcp_tools=True)

    def test_delegating_further_disqualifies_it(self) -> None:
        assert not _reads_only(_reader("knowledge", "subagents"), "none", mcp_tools=False)

    @pytest.mark.parametrize("workspace", ["parent", "own"])
    def test_any_workspace_disqualifies_it(self, workspace: Literal["parent", "own"]) -> None:
        assert not _reads_only(_reader("knowledge"), workspace, mcp_tools=False)


class TestWhichRunsThePilotTakes:
    def test_one_pinned_read_only_sync_delegate_qualifies(self) -> None:
        assert _harness_eligible(SubagentsConfig(), [_pinned()], None)

    def test_a_delegate_pinned_to_sync_qualifies(self) -> None:
        assert _harness_eligible(SubagentsConfig(), [_pinned(preferred_mode="sync")], None)

    def test_two_delegates_do_not(self) -> None:
        assert not _harness_eligible(SubagentsConfig(), [_pinned(), _pinned(name="writer")], None)

    def test_no_delegate_does_not(self) -> None:
        assert not _harness_eligible(SubagentsConfig(), [], None)

    @pytest.mark.parametrize(
        "delegate",
        [
            pytest.param(_pinned(read_only=False), id="writes"),
            pytest.param(_pinned(agent_id=None, agent_version_id=None), id="inline specialist"),
            pytest.param(_pinned(remote=True), id="another system's agent"),
            pytest.param(_pinned(preferred_mode="async"), id="background"),
            pytest.param(_pinned(preferred_mode="auto"), id="the model chooses"),
        ],
    )
    def test_a_delegate_outside_the_pilot_does_not(self, delegate: ResolvedSubagent) -> None:
        assert not _harness_eligible(SubagentsConfig(), [delegate], None)

    def test_a_discovered_delegate_does_not(self) -> None:
        async def still_allowed() -> None:
            return None

        assert not _harness_eligible(SubagentsConfig(), [_pinned(authorize=still_allowed)], None)

    @pytest.mark.parametrize(
        "config",
        [
            pytest.param(SubagentsConfig(mode="async"), id="background mode"),
            pytest.param(SubagentsConfig(mode="auto"), id="auto mode"),
            pytest.param(SubagentsConfig(allow_questions=True), id="questions"),
            pytest.param(SubagentsConfig(allow_any_agent=True), id="catalog"),
        ],
    )
    def test_a_delegation_policy_outside_the_pilot_does_not(self, config: SubagentsConfig) -> None:
        assert not _harness_eligible(config, [_pinned()], None)


class TestTheEngineARunUses:
    def test_the_library_while_the_pilot_is_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(settings, "HARNESS_SUBAGENTS_PILOT", False)
        assert _delegation_engine(SubagentsConfig(), [_pinned()], None, pinned=None) == "library"

    def test_harness_for_a_qualifying_run_once_it_is_on(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "HARNESS_SUBAGENTS_PILOT", True)
        assert _delegation_engine(SubagentsConfig(), [_pinned()], None, pinned=None) == "harness"

    def test_the_library_for_a_run_outside_it_even_when_on(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "HARNESS_SUBAGENTS_PILOT", True)
        engine = _delegation_engine(
            SubagentsConfig(), [_pinned(read_only=False)], None, pinned=None
        )
        assert engine == "library"

    def test_a_run_parked_on_harness_resumes_on_it_after_the_pilot_is_switched_off(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "HARNESS_SUBAGENTS_PILOT", False)
        assert (
            _delegation_engine(SubagentsConfig(), [_pinned()], None, pinned="harness") == "harness"
        )

    def test_a_run_parked_on_the_library_resumes_on_it_after_the_pilot_is_switched_on(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, "HARNESS_SUBAGENTS_PILOT", True)
        assert (
            _delegation_engine(SubagentsConfig(), [_pinned()], None, pinned="library") == "library"
        )

    def test_a_run_parked_on_harness_whose_delegation_no_longer_fits_is_refused(self) -> None:
        with pytest.raises(BadRequestError) as refused:
            _delegation_engine(
                SubagentsConfig(), [_pinned(read_only=False)], None, pinned="harness"
            )
        assert refused.value.details == {"delegation_engine": "harness"}


def test_the_pilot_is_off_by_default() -> None:
    assert type(agent_runner.settings).model_fields["HARNESS_SUBAGENTS_PILOT"].default is False


class _Decides:
    """The run's approval channel: parks a first ask and grants what a person approved."""

    def __init__(self) -> None:
        self.asked: list[ApprovalRequest] = []
        self.approved: set[str] = set()

    async def __call__(self, request: ApprovalRequest) -> ApprovalGranted | ApprovalPending:
        self.asked.append(request)
        if request.tool_call_id in self.approved:
            return ApprovalGranted(request.tool_args)
        return ApprovalPending()


@dataclass
class _Turn:
    """One turn of a parent run on one engine, and what it left behind."""

    output: object
    messages: list[ModelMessage]
    stash: DelegationStash
    frames: list[SubagentEvent]
    deps: AgentDeps


def _engine_runtime(
    engine: DelegationEngine,
    delegate: ResolvedSubagent,
    *,
    stash: DelegationStash,
    ledger: SpendLedger,
    recorder: Recorder,
) -> SubagentRuntime:
    return replace(a_runtime(delegate, ledger=ledger, record=recorder), engine=engine, stash=stash)


async def _turn(
    engine: DelegationEngine,
    delegate: ResolvedSubagent,
    *,
    decides: _Decides,
    recorder: Recorder,
    stash: DelegationStash,
    history: list[ModelMessage] | None = None,
    results: DeferredToolResults | None = None,
    metadata: dict[str, Any] | None = None,
    ledger: SpendLedger | None = None,
) -> _Turn:
    ledger = SpendLedger() if ledger is None else ledger
    runtime = _engine_runtime(engine, delegate, stash=stash, ledger=ledger, recorder=recorder)
    sink = Sink()
    parent = PydanticAgent(
        delegating_to("researcher"),
        output_type=[str, DeferredToolRequests],
        capabilities=[a_capability(runtime)],
        deps_type=AgentDeps,
    )
    deps = AgentDeps(
        organization_id=uuid4(),
        run_id=uuid4(),
        subagent_events=sink,
        request_approval=decides,
        metadata=metadata or {},
    )
    result = await parent.run(
        None if history else "find the price",
        deps=deps,
        message_history=history,
        deferred_tool_results=results,
    )
    return _Turn(result.output, result.all_messages(), stash, sink.frames, deps)


def _paused(turn: _Turn, decides: _Decides, engine: DelegationEngine) -> PausedRunState:
    """The paused state the runner writes for this turn, read back as the column holds it."""
    (asked,) = decides.asked
    (parked,) = turn.stash.parked
    approval_id = str(uuid4())
    state = PausedRunState(
        messages=ModelMessagesTypeAdapter.dump_python(turn.messages, mode="json"),
        tool_call_ids={approval_id: asked.tool_call_id},
        delegated_approvals={approval_id: parked.task_id},
        delegations=_delegation_frames(turn.stash.parked, {}),
        delegation_engine=engine,
        harness_delegations={
            state_id: base64.b64encode(stored).decode()
            for state_id, stored in turn.stash.harness_states.items()
        },
    )
    return PausedRunState.model_validate_json(state.model_dump_json())


async def _park_and_resume(
    engine: DelegationEngine, *, metadata: dict[str, Any] | None = None
) -> tuple[_Turn, PausedRunState, _Turn, Recorder, list[AgentDeps]]:
    seen: list[AgentDeps] = []
    delegate = replace(
        a_delegate(model=one_tool_call(), gated=True, seen=seen),
        agent_id=uuid4(),
        agent_version_id=uuid4(),
        read_only=True,
    )
    decides = _Decides()
    recorder = Recorder(uuid4())
    parked = await _turn(
        engine,
        delegate,
        decides=decides,
        recorder=recorder,
        stash=DelegationStash(),
        metadata=metadata,
    )
    state = _paused(parked, decides, engine)
    plan = _resume_plan(state, {})
    decides.approved.add(decides.asked[0].tool_call_id)
    resumed = await _turn(
        engine,
        delegate,
        decides=decides,
        recorder=recorder,
        stash=DelegationStash(
            resuming=plan.delegations,
            spent=plan.spent,
            started=plan.started,
            engine=state.delegation_engine,
            harness_states={
                state_id: base64.b64decode(stored)
                for state_id, stored in state.harness_delegations.items()
            },
        ),
        history=ModelMessagesTypeAdapter.validate_python(state.messages),
        results=plan.results,
        metadata=metadata,
    )
    return parked, state, resumed, recorder, seen


@pytest.mark.anyio
class TestBothEnginesBehaveAlike:
    """The same delegation, run on each engine, as the runner parks and continues it."""

    @pytest.mark.parametrize("engine", ["library", "harness"])
    async def test_a_delegation_answers_and_is_recorded_once(
        self, engine: DelegationEngine
    ) -> None:
        recorder = Recorder(uuid4())
        ledger = SpendLedger()
        delegate = replace(
            a_delegate(model=answering(ledger=ledger)),
            agent_id=uuid4(),
            agent_version_id=uuid4(),
            read_only=True,
        )

        turn = await _turn(
            engine,
            delegate,
            decides=_Decides(),
            recorder=recorder,
            stash=DelegationStash(),
            ledger=ledger,
        )

        assert isinstance(turn.output, str)
        assert turn.output.startswith("relayed: found it")
        assert [(outcome.status, outcome.cost_usd) for outcome in recorder.outcomes] == [
            ("completed", ENTRY.cost_usd)
        ]
        assert [frame.kind for frame in turn.frames] == [
            "subagent_start",
            "subagent_text_delta",
            "subagent_complete",
        ]

    @pytest.mark.parametrize("engine", ["library", "harness"])
    async def test_a_delegate_that_stops_for_a_person_parks_the_run_and_continues_once_approved(
        self, engine: DelegationEngine
    ) -> None:
        parked, state, resumed, recorder, seen = await _park_and_resume(engine)

        assert isinstance(parked.output, DeferredToolRequests)
        assert [frame.kind for frame in parked.frames][-1] == "subagent_awaiting_approval"
        assert isinstance(resumed.output, str)
        assert resumed.output.startswith("relayed: found it")
        assert len(seen) == 1, "the approved tool runs exactly once, after the approval"
        assert [outcome.status for outcome in recorder.outcomes] == ["completed"]
        opened = {frame.task_id for frame in parked.frames}
        assert {frame.task_id for frame in resumed.frames} == opened, "one panel across the park"
        assert state.delegation_engine == engine

    @pytest.mark.parametrize("engine", ["library", "harness"])
    async def test_a_continued_delegate_goes_on_from_what_it_had_counted(
        self, engine: DelegationEngine
    ) -> None:
        _, state, _, _, seen = await _park_and_resume(engine)

        (frame,) = state.delegations
        assert frame.run_counts is not None
        assert frame.run_counts.requests == 1, "the delegate asked once before it stopped"
        (continued,) = seen
        assert continued.carried_counts == frame.run_counts

    @pytest.mark.parametrize("engine", ["library", "harness"])
    async def test_a_delegate_runs_on_its_own_copy_of_the_runs_deps(
        self, engine: DelegationEngine
    ) -> None:
        _, _, resumed, _, seen = await _park_and_resume(engine)

        (delegates,) = seen
        assert delegates.organization_id == resumed.deps.organization_id
        assert delegates.delegated and not resumed.deps.delegated
        assert delegates.metadata is not resumed.deps.metadata

    async def test_only_the_harness_engine_keeps_a_stored_child_state(self) -> None:
        _, library, _, _, _ = await _park_and_resume("library")
        _, harness, resumed, _, _ = await _park_and_resume("harness")

        assert library.harness_delegations == {}
        assert library.delegations[0].forwarded is None
        assert library.delegations[0].messages, "the library keeps the delegate's place itself"
        assert len(harness.harness_delegations) == 1
        assert harness.delegations[0].forwarded is not None
        assert harness.delegations[0].messages == [], "the stored state is not kept twice"
        assert resumed.stash.harness_states == {}, "a stored state continues one delegation once"

    async def test_a_library_paused_state_reads_as_it_did_before_the_pilot(self) -> None:
        _, state, _, _, _ = await _park_and_resume("library")

        stored = json.loads(state.model_dump_json())

        assert "delegation_engine" not in stored
        assert "harness_delegations" not in stored
        assert "forwarded" not in stored["delegations"][0]


@pytest.mark.anyio
@pytest.mark.security
async def test_the_stored_child_state_holds_none_of_the_runs_credentials() -> None:
    _, state, _, _, _ = await _park_and_resume("harness", metadata={"api_key": _SECRET})

    stored = b"".join(base64.b64decode(blob) for blob in state.harness_delegations.values())

    assert stored
    assert _SECRET.encode() not in stored
    assert _SECRET not in state.model_dump_json()


def _reporting() -> FunctionModel:
    """A parent that delegates once and answers with whatever came back."""

    def respond(messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        back = [
            part
            for message in messages
            for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        if back:
            return ModelResponse(parts=[TextPart(str(back[-1].content))])
        return ModelResponse(
            parts=[ToolCallPart(TASK_TOOL, {"description": "x", "subagent_type": "researcher"})]
        )

    return FunctionModel(respond)


async def _delegating_once(
    engine: DelegationEngine, delegate: ResolvedSubagent
) -> tuple[str, Recorder]:
    recorder = Recorder(uuid4())
    runtime = replace(
        a_runtime(
            replace(delegate, agent_id=uuid4(), agent_version_id=uuid4(), read_only=True),
            ledger=SpendLedger(),
            record=recorder,
        ),
        engine=engine,
    )
    parent = PydanticAgent(
        _reporting(),
        output_type=[str, DeferredToolRequests],
        capabilities=[a_capability(runtime)],
        deps_type=AgentDeps,
    )
    deps = AgentDeps(organization_id=uuid4(), run_id=uuid4(), subagent_events=Sink())
    try:
        result = await parent.run("go", deps=deps)
    except UsageLimitExceeded as error:
        return f"stopped: {error}", recorder
    return str(result.output), recorder


@pytest.mark.anyio
class TestBothEnginesFailAlike:
    @pytest.mark.parametrize("engine", ["library", "harness"])
    async def test_a_crashing_delegate_is_reported_to_the_parent_and_recorded_failed(
        self, engine: DelegationEngine
    ) -> None:
        answer, recorder = await _delegating_once(engine, a_delegate(model=crashing("upstream")))

        assert "crashed: RuntimeError" in answer
        ((status, error),) = [(outcome.status, outcome.error) for outcome in recorder.outcomes]
        assert status == "failed"
        assert error is not None
        assert "upstream" not in error, "the provider's own words never reach the row"

    @pytest.mark.parametrize("engine", ["library", "harness"])
    async def test_a_delegate_past_its_step_limit_stops_the_run_and_is_recorded_failed(
        self, engine: DelegationEngine
    ) -> None:
        answer, recorder = await _delegating_once(engine, a_delegate(model=looping(), max_steps=2))

        assert answer.startswith("stopped: ")
        ((status, error),) = [(outcome.status, outcome.error) for outcome in recorder.outcomes]
        assert status == "failed"
        assert error is not None
        assert error.startswith("usage limit exceeded: ")
        assert "request_limit of 2" in error, "the delegate's own max_steps, not the run's"


@pytest.mark.anyio
class TestTheStoredChildState:
    async def test_a_stored_state_is_taken_once(self) -> None:
        states: dict[str, bytes] = {}
        store = PausedStateStore(states)

        await store.save("s-1", b"state")

        assert await store.take("s-1") == b"state"
        assert await store.take("s-1") is None
        assert states == {}

    async def test_a_state_larger_than_a_paused_run_may_hold_is_refused(self) -> None:
        states: dict[str, bytes] = {}
        store = PausedStateStore(states, max_bytes=4)

        with pytest.raises(BadRequestError) as refused:
            await store.save("s-1", b"12345")

        assert refused.value.details == {"size_bytes": 5, "limit_bytes": 4}
        assert states == {}

    async def test_the_default_ceiling_bounds_a_stopped_delegates_conversation(self) -> None:
        store = PausedStateStore({})

        with pytest.raises(BadRequestError):
            await store.save("s-1", b"x" * (HARNESS_STATE_MAX_BYTES + 1))


class TestAPausedStateWrittenBeforeThePilot:
    STORED: ClassVar[dict[str, Any]] = {
        "messages": [],
        "tool_call_ids": {"7d3c1a8e-0000-4000-8000-000000000001": "call-ping"},
        "delegated_approvals": {"7d3c1a8e-0000-4000-8000-000000000001": "task-1"},
        "delegations": [
            {
                "tool_call_id": "call-task",
                "task_id": "task-1",
                "subagent": "researcher",
                "messages": [{"kind": "request", "parts": []}],
            }
        ],
    }
    """A paused run as the column held it before the pilot: no engine, no stored states."""

    def test_it_loads_as_a_library_run(self) -> None:
        state = PausedRunState.model_validate(self.STORED)

        assert state.delegation_engine == "library"
        assert state.harness_delegations == {}
        assert state.delegations[0].forwarded is None

    def test_it_resumes_as_it_did(self) -> None:
        plan = _resume_plan(PausedRunState.model_validate(self.STORED), {})

        assert set(plan.results.approvals) == {"call-task"}
        assert plan.results.metadata == {}
        assert set(plan.delegations["call-task"].results.approvals) == {"call-ping"}


class TestWhenThePilotIsOff:
    def test_a_library_run_never_constructs_the_harness_engine(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.agents.capabilities.subagents import _harness

        def refuse(**_kwargs: object) -> None:
            raise AssertionError("the harness engine was constructed for a library run")

        monkeypatch.setattr(_harness, "build_harness_delegation", refuse)

        assert type(a_capability(a_runtime(a_delegate()))).__name__ == "Delegation"

    def test_a_library_run_never_imports_the_harness_engine(self) -> None:
        script = (
            "import sys\n"
            "from tests.test_subagents_capability import a_capability, a_delegate, a_runtime\n"
            "a_capability(a_runtime(a_delegate()))\n"
            "assert 'app.agents.capabilities.subagents._harness' not in sys.modules\n"
            "assert 'pydantic_ai_harness.sub_agents' not in sys.modules\n"
        )
        ran = subprocess.run(
            [sys.executable, "-c", script],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert ran.returncode == 0, ran.stderr[-2000:]


def _pilot(capability: object) -> SubAgent[AgentDeps]:
    assert isinstance(capability, HarnessDelegation)
    assert isinstance(capability.wrapped, SubAgents)
    (configured,) = capability.wrapped.agents
    return configured


@pytest.mark.anyio
class TestTheEngineEdges:
    async def test_the_delegate_tool_is_left_alone_when_harness_offers_none(self) -> None:
        shaped = _TaskShaped(wrapped=FunctionToolset[AgentDeps]([]))

        assert await shaped.get_tools(a_context()) == {}

    async def test_the_pilot_agent_refuses_a_run_outside_the_delegating_toolset(self) -> None:
        configured = _pilot(a_capability(replace(a_runtime(a_delegate()), engine="harness")))

        with pytest.raises(RuntimeError, match="outside the delegating toolset"):
            await configured.agent.run("x", deps=AgentDeps())

    def test_the_pilot_agent_is_built_only_when_read(self) -> None:
        built: list[str] = []
        delegate = replace(a_delegate(), build=lambda: built.append("built") or Agent("test"))
        configured = _pilot(a_capability(replace(a_runtime(delegate), engine="harness")))

        assert built == []
        assert isinstance(configured.agent, WrapperAgent)
        assert configured.agent.wrapped.name is None
        assert built == ["built"]

    async def test_a_tool_other_than_the_delegate_tool_passes_through_unchanged(self) -> None:
        def echo(said: str) -> str:
            return said

        shaped = _TaskShaped(wrapped=FunctionToolset[AgentDeps]([echo]))
        ctx = a_context()
        tools = await shaped.get_tools(ctx)

        assert await shaped.call_tool("echo", {"said": "hi"}, ctx, tools["echo"]) == "hi"

    def test_the_delegating_toolset_is_built_once(self) -> None:
        capability = a_capability(replace(a_runtime(a_delegate()), engine="harness"))

        assert capability.get_toolset() is capability.get_toolset()


class TestTheRunnerCarriesTheEngineAcrossAPark:
    def test_a_park_writes_the_engine_and_the_stored_states(self) -> None:
        prepared = _prepared()
        prepared.stash.engine = "harness"
        prepared.stash.harness_states = {"state-1": b"child state"}

        parked = AgentRunnerService._parked_tree(
            prepared, PausedRunState(messages=[], tool_call_ids={}), []
        )

        stored = PausedRunState.model_validate_json(parked.model_dump_json())
        assert stored.delegation_engine == "harness"
        assert stored.harness_delegations == {"state-1": base64.b64encode(b"child state").decode()}

    def test_a_run_that_delegated_on_nothing_parks_as_a_library_run(self) -> None:
        parked = AgentRunnerService._parked_tree(
            _prepared(), PausedRunState(messages=[], tool_call_ids={}), []
        )

        assert parked.delegation_engine == "library"
        assert "delegation_engine" not in parked.model_dump()

    @pytest.mark.anyio
    async def test_a_resume_hands_the_engine_and_the_stored_states_back(self) -> None:
        ctx = _ctx()
        run = _parked_run(
            user_id=ctx.user_id,
            surface=RunSurface.WEB.value,
            paused_state={
                "messages": [],
                "tool_call_ids": {},
                "delegation_engine": "harness",
                "harness_delegations": {"state-1": base64.b64encode(b"child state").decode()},
            },
        )
        prepared = _prepared()
        prepared.run = run
        service = AgentRunnerService(_db())
        continued = AsyncMock(
            return_value=RunSegment(output="continued", run=run, tool_calls=[], settled={})
        )
        with (
            patch(
                "app.services.agent_runner.agent_run_repo.claim_parked_run",
                AsyncMock(return_value=run),
            ),
            patch(
                "app.services.agent_runner.agent_run_repo.list_approvals_for_run",
                AsyncMock(return_value=[]),
            ),
            patch.object(
                service,
                "_parked_spec",
                AsyncMock(return_value=(MagicMock(), AgentSpec(name="Clerk"))),
            ),
            patch.object(service, "_assemble", AsyncMock(return_value=prepared)) as assemble,
            patch.object(service, "_run", continued),
        ):
            await service.resume(ctx, run.id)

        assert assemble.await_args is not None
        assert assemble.await_args.kwargs["delegation_engine"] == "harness"
        assert assemble.await_args.kwargs["harness_states"] == {"state-1": b"child state"}


class TestWhatAParkForwards:
    @pytest.mark.parametrize(
        ("engine", "forwarded"),
        [("library", None), ("harness", {"sub_agent_run": {"state_id": "s-1"}})],
    )
    def test_only_the_harness_engine_keeps_the_signals_approval_metadata(
        self, engine: DelegationEngine, forwarded: dict[str, Any] | None
    ) -> None:
        runtime = replace(a_runtime(a_delegate()), engine=engine)
        journal = DelegationJournal(runtime=runtime, mode="sync", max_fanout=3, depth=0)
        journal.tasks = TaskManager()
        delegation = journal.begin(
            delegate=runtime.named("researcher"),
            name="researcher",
            prompt="x",
            tool_args={},
            tool_call_id="the-task-call",
        )
        handle = TaskHandle(task_id="4f2a1b8c", subagent_name="researcher", description="x")
        journal.tasks.handles[handle.task_id] = handle
        delegation.task_id = handle.task_id

        journal.park(delegation, ApprovalRequired(metadata={"sub_agent_run": {"state_id": "s-1"}}))

        (parked,) = runtime.stash.parked
        assert parked.forwarded == forwarded
