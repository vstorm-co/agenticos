"""Run limits: answer at the step limit, cap a tool's calls, and say what is left.

The model is scripted, so what the run was told and what it was allowed to do is
exactly what these tests read back. The gate tests run the real approval gate and
the real `ApprovalChannel`: a refusal that came before anybody was asked, and an
approved call that ran once on resume, are only true of that pairing.
"""

import uuid
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_ai import Agent, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults, ToolApproved
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import UsageLimits
from pydantic_ai_harness.wrap_up_at_limits import WrapUpPart, wrapped_up_by

from app.agents.approval import ApprovalDecision, ApprovalGranted, ApprovalPending, ApprovalRequest
from app.agents.capabilities import (
    REGISTRY,
    CapabilityBinding,
    CapabilityBuildContext,
    CapabilityToolInfo,
    get,
    load_builtins,
    register,
)
from app.agents.capabilities._registry import ToolOverride
from app.agents.capabilities.approval import ApprovalGate
from app.agents.capabilities.budget import BudgetExceeded, SpendEntry
from app.agents.capabilities.run_limits import (
    RUN_LIMITS_CAPABILITY_ID,
    RunLimitsConfig,
    RunToolBudgets,
    run_is_wrapping_up,
    tool_names_by_id,
)
from app.agents.code_mode import CodeCalls, code_mode
from app.agents.deps import AgentDeps
from app.agents.factory import build_agent
from app.agents.manifest import RunRecorder
from app.agents.mcp import NEEDS_APPROVAL
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.core.exceptions import BadRequestError
from app.db.models.agent_run import PartialReason, RunStatus
from app.services.agent_registry import AgentRegistryService
from app.services.agent_runner import AgentRunnerService, ApprovalChannel, _partial_reason
from tests.test_agent_registry import _ctx, _db, _spec
from tests.test_approval_gate import _model_spec

pytestmark = pytest.mark.anyio

CAP = "test_limited_tools"
ran: list[tuple[str, str]] = []
"""Every tool call that actually executed, as (tool, argument)."""

ARGUMENT = {"lookup": "q", "send": "to", "find_record": "q"}
OVER = "app.services.agent_registry"


class _Tools(AbstractCapability[Any]):
    def get_toolset(self) -> FunctionToolset[Any]:
        toolset: FunctionToolset[Any] = FunctionToolset()

        def lookup(q: str) -> str:
            """Look something up."""
            ran.append(("lookup", q))
            return f"found {q}"

        def send(to: str) -> str:
            """Send something to somebody."""
            ran.append(("send", to))
            return f"sent {to}"

        toolset.add_function(lookup, takes_ctx=False)
        toolset.add_function(send, takes_ctx=False)
        return toolset


@pytest.fixture(autouse=True)
def _registered() -> Any:
    load_builtins()
    ran.clear()

    @register(
        id=CAP,
        name="Limited tools",
        category="test",
        description="Two tools to count",
        tools=(
            CapabilityToolInfo(id="lookup", description="Look something up."),
            CapabilityToolInfo(id="send", description="Send something to somebody."),
        ),
    )
    def _build(ctx: CapabilityBuildContext) -> _Tools:
        return _Tools()

    yield
    REGISTRY.pop(CAP)


Seen = list[tuple[list[ModelMessage], AgentInfo]]


def _script(calls: Sequence[str], *, seen: Seen | None = None) -> FunctionModel:
    """A model that makes these tool calls one per request, then answers.

    A request with tools off - the wrap-up - is answered in text whatever is left.
    Every call has its own argument and its own id, so none reads as a repeat.
    """
    queue = list(calls)
    made = 0

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal made
        if seen is not None:
            seen.append((messages, info))
        if (info.model_settings or {}).get("tool_choice") == "none" or not queue:
            return ModelResponse(parts=[TextPart("Here is what I have.")])
        tool = queue.pop(0)
        made += 1
        return ModelResponse(
            parts=[ToolCallPart(tool, {ARGUMENT[tool]: f"a{made}"}, tool_call_id=f"call-{made}")]
        )

    return FunctionModel(respond)


def _build(
    *,
    limits: dict[str, Any] | None = None,
    steps: int = 10,
    tool_approval: dict[str, Any] | None = None,
    rename: dict[str, Any] | None = None,
    channel: ApprovalChannel | None = None,
    code: bool = False,
    run_limit_usd: Decimal | None = None,
):
    bindings = [
        CapabilityBindingSpec(
            id=CAP, tool_approval=tool_approval or {}, tool_overrides=rename or {}
        )
    ]
    if limits is not None:
        bindings.append(CapabilityBindingSpec(id=RUN_LIMITS_CAPABILITY_ID, config=limits))
    spec = AgentSpec(
        name="Limited",
        max_steps=steps,
        capabilities=bindings,
        **({"code_mode": {"enabled": True}} if code else {}),
    )
    return build_agent(
        spec,
        _model_spec(),
        organization_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
        request_approval=channel,
        run_limit_usd=run_limit_usd,
    )


async def _run(built: Any, model: FunctionModel, **kwargs: Any) -> Any:
    with built.agent.override(model=model):
        return await built.agent.run(
            "go", deps=built.deps, usage_limits=built.usage_limits, **kwargs
        )


def _returns(result: Any) -> list[ToolReturnPart]:
    return [
        part
        for message in result.all_messages()
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]


def _channel() -> ApprovalChannel:
    return ApprovalChannel(organization_id=uuid.uuid4(), agent_id=uuid.uuid4(), run_id=uuid.uuid4())


class TestTheCapability:
    def test_the_settings_and_their_defaults(self) -> None:
        config = RunLimitsConfig()
        properties = RunLimitsConfig.model_json_schema().get("properties", {})

        assert set(properties) == {"report_remaining", "total_tool_calls", "per_tool"}
        assert config.report_remaining is True
        assert config.total_tool_calls is None
        assert config.per_tool == {}
        assert all(entry.get("title") for entry in properties.values())

    @pytest.mark.parametrize(
        "bad", [{"total_tool_calls": 0}, {"per_tool": {"lookup": 0}}, {"per_tool": {"lookup": -1}}]
    )
    def test_a_budget_below_one_is_refused(self, bad: dict[str, Any]) -> None:
        with pytest.raises(BadRequestError):
            get(RUN_LIMITS_CAPABILITY_ID).validate_config(bad)

    def test_it_is_registered_without_tools_or_a_secret(self) -> None:
        definition = get(RUN_LIMITS_CAPABILITY_ID)

        assert definition.tools == ()
        assert definition.config_schema is RunLimitsConfig
        assert definition.secret is None

    def test_it_has_a_readme(self) -> None:
        readme = (
            Path(__file__).resolve().parents[1]
            / "app"
            / "agents"
            / "capabilities"
            / "run_limits"
            / "README.md"
        )

        assert readme.read_text(encoding="utf-8").startswith("# Run limits")

    def test_the_tool_names_follow_the_renames_of_every_binding(self) -> None:
        names = tool_names_by_id(
            [
                CapabilityBinding(CAP, tool_overrides={}),
                CapabilityBinding(
                    "charts", tool_overrides={"create_chart": ToolOverride(name="draw")}
                ),
                CapabilityBinding("web_fetch", enabled=False),
            ]
        )

        assert names["lookup"] == frozenset({"lookup"})
        assert names["create_chart"] == frozenset({"draw"})
        assert "web_fetch" not in names


class TestWrapUp:
    async def test_a_run_at_its_step_limit_answers_instead_of_failing(self) -> None:
        seen: Seen = []
        built = _build(limits={}, steps=3)

        result = await _run(built, _script(["lookup"] * 10, seen=seen))

        assert result.output == "Here is what I have."
        assert wrapped_up_by(result.new_messages()) == "request_limit"
        assert len(seen) == 3
        # Tools stay defined (the cached prefix) and are switched off for the last request.
        choices = [(info.model_settings or {}).get("tool_choice") for _, info in seen]
        assert choices == [None, None, "none"]
        assert len(ran) == 2

    async def test_a_run_without_the_capability_still_fails_at_the_limit(self) -> None:
        """Pinned: nothing about the limit changes for an agent that did not ask for it."""
        built = _build(steps=3)

        with pytest.raises(UsageLimitExceeded):
            await _run(built, _script(["lookup"] * 10))

    async def test_a_tool_call_limit_wraps_up_too(self) -> None:
        seen: Seen = []
        built = _build(limits={})

        with built.agent.override(model=_script(["lookup"] * 10, seen=seen)):
            result = await built.agent.run(
                "go",
                deps=built.deps,
                usage_limits=UsageLimits(request_limit=50, tool_calls_limit=2),
            )

        assert result.output == "Here is what I have."
        assert wrapped_up_by(result.new_messages()) == "tool_calls_limit"
        assert len(ran) == 2

    @pytest.mark.security
    async def test_a_spent_budget_wins_over_the_wrap_up(self) -> None:
        """The platform's money cap is not a limit a run may answer its way past."""
        built = _build(limits={}, steps=3, run_limit_usd=Decimal("0.5"))
        spent = SpendEntry(
            model_name="gpt-4.1",
            input_tokens=1,
            output_tokens=1,
            cost_usd=Decimal("5"),
            priced=True,
        )
        model = _script(["lookup"] * 10)

        # The cap is crossed by the first step's call, so the wrap-up request is refused.
        original = model.function

        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            if len(messages) == 3:
                built.ledger.book(spent)
            return original(messages, info)  # type: ignore[misc]

        with pytest.raises(BudgetExceeded):
            await _run(built, FunctionModel(respond))


class TestRemainingReport:
    async def test_the_remaining_steps_are_reported_by_default(self) -> None:
        seen: Seen = []
        built = _build(limits={}, steps=4)

        await _run(built, _script(["lookup"] * 10, seen=seen))

        reports = [_report(messages) for messages, _ in seen]
        assert reports[0] == "- this run: 4 requests including this one"
        assert reports[1] == "- this run: 3 requests including this one"
        assert reports[2] == "- this run: 2 requests including this one"

    async def test_it_can_be_switched_off(self) -> None:
        seen: Seen = []
        built = _build(limits={"report_remaining": False}, steps=4)

        await _run(built, _script(["lookup"] * 10, seen=seen))

        assert [_report(messages) for messages, _ in seen] == [None] * len(seen)

    async def test_it_is_said_for_one_request_and_the_prefix_before_it_never_moves(self) -> None:
        seen: Seen = []
        built = _build(limits={}, steps=5)

        await _run(built, _script(["lookup"] * 10, seen=seen))

        assert len(seen) >= 4
        for index, (messages, _) in enumerate(seen):
            # Said only in the newest request: an earlier request's copy is not resent.
            earlier = [
                str(getattr(part, "content", ""))
                for message in messages[:-1]
                for part in message.parts
            ]
            assert not [text for text in earlier if "Budget remaining" in text]
            if index:
                before = seen[index - 1][0]
                assert messages[: len(before) - 1] == before[:-1]
                assert messages[0].parts[0] == before[0].parts[0]

    async def test_it_never_says_a_sum_of_money(self) -> None:
        seen: Seen = []
        built = _build(limits={}, steps=4, run_limit_usd=Decimal("2"))

        await _run(built, _script(["lookup"] * 10, seen=seen))

        said = " ".join(
            str(part.content)
            for messages, _ in seen
            for part in messages[-1].parts
            if "Budget remaining" in str(getattr(part, "content", ""))
        )
        assert said and "$" not in said and "cost" not in said.lower()


def _report(messages: list[ModelMessage]) -> str | None:
    """The remaining-steps line the newest request carries, if any."""
    for part in messages[-1].parts:
        text = str(getattr(part, "content", ""))
        if "Budget remaining" in text:
            return text.removeprefix("<system>").removesuffix("</system>").splitlines()[-1]
    return None


class TestToolBudgets:
    @pytest.mark.security
    async def test_a_tool_past_its_own_budget_is_refused_and_the_run_goes_on(self) -> None:
        built = _build(limits={"per_tool": {"lookup": 2}})

        result = await _run(built, _script(["lookup"] * 4))

        assert [call for call in ran if call[0] == "lookup"] == [("lookup", "a1"), ("lookup", "a2")]
        returns = [str(part.content) for part in _returns(result)]
        assert returns[2:] == ["2 of 2 `lookup` calls used; no more are allowed in this run."] * 2
        assert result.output == "Here is what I have."

    async def test_the_total_counts_every_tool(self) -> None:
        built = _build(limits={"total_tool_calls": 3})

        result = await _run(built, _script(["lookup", "send", "lookup", "send", "lookup"]))

        assert len(ran) == 3
        assert str(_returns(result)[3].content) == (
            "3 of 3 tool calls used; no more are allowed in this run."
        )

    async def test_a_budget_is_off_until_it_is_set(self) -> None:
        built = _build(limits={})

        await _run(built, _script(["lookup"] * 6))

        assert len(ran) == 6

    async def test_a_budget_follows_the_tool_across_a_rename(self) -> None:
        built = _build(
            limits={"per_tool": {"lookup": 1}}, rename={"lookup": {"name": "find_record"}}
        )

        result = await _run(built, _script(["find_record", "find_record"]))

        assert ran == [("lookup", "a1")]
        assert str(_returns(result)[1].content).startswith("1 of 1 `find_record` calls used")

    async def test_a_refusal_reaches_the_model_untouched_by_the_error_wrappers(self) -> None:
        built = _build(limits={"per_tool": {"lookup": 1}})

        result = await _run(built, _script(["lookup", "lookup"]))

        refusal = _returns(result)[1]
        assert refusal.outcome == "success"
        assert refusal.content == "1 of 1 `lookup` calls used; no more are allowed in this run."
        assert refusal.metadata is not None and refusal.metadata["reason"] == "per_tool"
        assert not [
            part
            for message in result.all_messages()
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, RetryPromptPart)
        ]

    @pytest.mark.parametrize(
        ("limits", "inner_calls_run"),
        [({"per_tool": {"lookup": 2}}, 2), ({"total_tool_calls": 3}, 2)],
    )
    async def test_code_mode_counts_the_script_and_the_calls_inside_it(
        self, limits: dict[str, int], inner_calls_run: int
    ) -> None:
        toolset: FunctionToolset[AgentDeps] = FunctionToolset()

        @toolset.tool_plain
        def lookup(q: str) -> str:
            ran.append(("lookup", q))
            return q

        script = (
            'a = await lookup(q="1")\nb = await lookup(q="2")\nc = await lookup(q="3")\n[a, b, c]'
        )
        calls = 0

        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            nonlocal calls
            calls += 1
            if calls == 1:
                return ModelResponse(
                    parts=[ToolCallPart("run_code", {"code": script}, tool_call_id="script")]
                )
            return ModelResponse(parts=[TextPart("done")])

        agent = Agent[AgentDeps, str](
            FunctionModel(respond),
            toolsets=[toolset],
            capabilities=[
                CodeCalls(RunRecorder()),
                ApprovalGate(),
                RunToolBudgets(
                    per_tool=limits.get("per_tool", {}), total=limits.get("total_tool_calls")
                ),
                code_mode(approval_required=frozenset(), asking=frozenset(), max_tool_calls=10),
            ],
        )

        result = await agent.run("go", deps=AgentDeps())

        assert result.output == "done"
        assert len([call for call in ran if call[0] == "lookup"]) == inner_calls_run


class TestTheGateAndTheBudget:
    """Which comes first: a budget that refuses a call before a person is asked."""

    @staticmethod
    def _agent(
        budgets: RunToolBudgets, model: FunctionModel, asked: list[ApprovalRequest]
    ) -> tuple[Agent[AgentDeps, str | DeferredToolRequests], AgentDeps]:
        toolset: FunctionToolset[AgentDeps] = FunctionToolset()

        @toolset.tool_plain(metadata={NEEDS_APPROVAL: True})
        def send(to: str) -> str:
            ran.append(("send", to))
            return f"sent {to}"

        @toolset.tool_plain
        def lookup(q: str) -> str:
            ran.append(("lookup", q))
            return q

        async def ask(request: ApprovalRequest) -> ApprovalDecision:
            asked.append(request)
            return ApprovalPending()

        agent = Agent[AgentDeps, str | DeferredToolRequests](
            model,
            output_type=str | DeferredToolRequests,
            toolsets=[toolset],
            # The gate first: it is the budget's ordering that puts it outside.
            capabilities=[ApprovalGate(required_tool_names=frozenset({"send"})), budgets],
        )
        return agent, AgentDeps(request_approval=ask)

    async def test_a_refused_call_is_refused_before_anybody_is_asked(self) -> None:
        asked: list[ApprovalRequest] = []
        agent, deps = self._agent(RunToolBudgets(total=1), _script(["lookup", "send"]), asked)

        result = await agent.run("go", deps=deps)

        assert result.output == "Here is what I have."
        assert asked == []
        assert ran == [("lookup", "a1")]
        assert "1 of 1 tool calls used" in str(_returns(result)[1].content)

    @pytest.mark.security
    async def test_two_parked_calls_cannot_overshoot_a_budget_of_one(self) -> None:
        asked: list[ApprovalRequest] = []

        def both(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            if len(messages) > 1:
                return ModelResponse(parts=[TextPart("done")])
            return ModelResponse(
                parts=[
                    ToolCallPart("send", {"to": "x"}, tool_call_id="one"),
                    ToolCallPart("send", {"to": "y"}, tool_call_id="two"),
                ]
            )

        agent, deps = self._agent(RunToolBudgets(per_tool={"send": 1}), FunctionModel(both), asked)

        result = await agent.run("go", deps=deps)

        assert isinstance(result.output, DeferredToolRequests)
        assert len(asked) == 1
        refused = [
            part for part in _returns(result) if "1 of 1 `send` calls used" in str(part.content)
        ]
        assert len(refused) == 1

    async def test_an_approved_call_runs_on_resume_is_counted_once_and_is_never_refused(
        self,
    ) -> None:
        asked: list[ApprovalRequest] = []
        captured: list[RunToolBudgets] = []

        class Capturing(RunToolBudgets):
            async def for_run(self, ctx: RunContext[AgentDeps]) -> Capturing:
                fresh = await super().for_run(ctx)
                assert isinstance(fresh, Capturing)
                captured.append(fresh)
                return fresh

        agent, deps = self._agent(Capturing(per_tool={"send": 1}), _script(["send", "send"]), asked)
        parked = await agent.run("go", deps=deps)
        assert isinstance(parked.output, DeferredToolRequests)
        carried = captured[-1].snapshot()
        # The parked call holds its slot: the budget is not handed back while it waits.
        assert carried.calls == {"send": 1}

        resumed_agent, resumed_deps = self._agent(
            Capturing(per_tool={"send": 1}, resume_from=lambda ctx: carried),
            _script(["send"]),
            asked,
        )
        resumed_deps = AgentDeps(
            request_approval=AsyncMock(return_value=ApprovalGranted(tool_args={"to": "a1"}))
        )
        resumed = await resumed_agent.run(
            None,
            deps=resumed_deps,
            message_history=parked.all_messages(),
            deferred_tool_results=DeferredToolResults(
                approvals={"call-1": ToolApproved(override_args={"to": "a1"})}
            ),
        )

        # The approved call ran although its budget was already used up, and once.
        assert ran == [("send", "a1")]
        assert captured[-1].snapshot().calls == {"send": 1}
        # The budget still holds for the next call: it is refused, not asked about.
        assert resumed.output == "Here is what I have."
        assert not [
            part
            for part in _returns(resumed)
            if "1 of 1 `send` calls used" not in str(part.content) and part.tool_call_id != "call-1"
        ]


class TestWhatTheRunKnowsAboutItsEnd:
    @staticmethod
    def _probe(seen: list[bool]) -> AbstractCapability[AgentDeps]:
        class Probe(AbstractCapability[AgentDeps]):
            async def before_tool_execute(
                self,
                ctx: RunContext[AgentDeps],
                *,
                call: ToolCallPart,
                tool_def: Any,
                args: dict[str, Any],
            ) -> dict[str, Any]:
                seen.append(run_is_wrapping_up(ctx))
                return args

        return Probe()

    @staticmethod
    def _agent(seen: list[bool], *extra: AbstractCapability[AgentDeps]) -> Agent[AgentDeps, str]:
        agent = Agent[AgentDeps, str](
            _script(["lookup", "lookup"]),
            capabilities=[TestWhatTheRunKnowsAboutItsEnd._probe(seen), *extra],
        )

        @agent.tool_plain
        def lookup(q: str) -> str:
            return q

        return agent

    async def test_a_run_that_was_told_to_wrap_up_knows_it(self) -> None:
        seen: list[bool] = []
        built = _build(limits={}, steps=3)
        with built.agent.override(model=_script(["lookup"] * 10)):
            result = await built.agent.run(
                "go",
                deps=built.deps,
                usage_limits=built.usage_limits,
                capabilities=[self._probe(seen)],
            )

        # Two tool rounds before the wrap-up request; the answer then comes with tools off.
        assert seen == [False, False]
        assert run_is_wrapping_up_in(result) is True

    async def test_a_run_with_no_request_left_knows_it_without_the_capability(self) -> None:
        seen: list[bool] = []

        with pytest.raises(UsageLimitExceeded):
            await self._agent(seen).run(
                "go", deps=AgentDeps(), usage_limits=UsageLimits(request_limit=1)
            )

        assert seen == [True]

    async def test_a_run_with_room_left_does_not(self) -> None:
        seen: list[bool] = []

        await self._agent(seen).run(
            "go", deps=AgentDeps(), usage_limits=UsageLimits(request_limit=5)
        )

        assert seen == [False, False]

    async def test_a_run_with_no_limits_does_not(self) -> None:
        seen: list[bool] = []

        await self._agent(seen).run("go", deps=AgentDeps())

        assert seen == [False, False]


def run_is_wrapping_up_in(result: Any) -> bool:
    """Whether a finished run's messages carry the wrap-up the helper looks for."""
    return wrapped_up_by(result.new_messages()) is not None


class TestPublishing:
    @staticmethod
    async def _problems(*bindings: CapabilityBindingSpec) -> list[str]:
        with (
            patch(f"{OVER}.credential_repo.get_profile", new=AsyncMock(return_value=MagicMock())),
            patch(f"{OVER}.credential_repo.get_profiles_by_ids", new=AsyncMock(return_value={})),
        ):
            try:
                await AgentRegistryService(_db()).validate_spec(
                    _ctx(),
                    _spec(capabilities=list(bindings), model_profile_id=uuid.uuid4()),
                )
            except BadRequestError as refused:
                assert refused.details is not None
                return list(refused.details["problems"])
        return []

    async def test_a_budget_on_an_unknown_tool_is_refused_naming_the_id(self) -> None:
        problems = await self._problems(
            CapabilityBindingSpec(id=CAP),
            CapabilityBindingSpec(id=RUN_LIMITS_CAPABILITY_ID, config={"per_tool": {"lokup": 1}}),
        )

        assert problems == [
            "Capability 'run_limits' sets a budget for 'lokup', which no tool of this agent has"
        ]

    async def test_a_budget_on_a_tool_the_agent_has_publishes(self) -> None:
        problems = await self._problems(
            CapabilityBindingSpec(id=CAP, tool_overrides={"lookup": {"name": "find_record"}}),
            CapabilityBindingSpec(
                id=RUN_LIMITS_CAPABILITY_ID, config={"per_tool": {"lookup": 1, "send": 2}}
            ),
        )

        assert problems == []

    async def test_a_budget_on_a_tool_of_a_switched_off_capability_is_refused(self) -> None:
        problems = await self._problems(
            CapabilityBindingSpec(id=CAP, enabled=False),
            CapabilityBindingSpec(id=RUN_LIMITS_CAPABILITY_ID, config={"per_tool": {"lookup": 1}}),
        )

        assert len(problems) == 1 and "'lookup'" in problems[0]

    async def test_a_switched_off_run_limits_checks_nothing(self) -> None:
        problems = await self._problems(
            CapabilityBindingSpec(
                id=RUN_LIMITS_CAPABILITY_ID, enabled=False, config={"per_tool": {"x": 1}}
            ),
        )

        assert problems == []


def _wrapped(limit: str) -> MagicMock:
    part = WrapUpPart(
        content=__import__("pydantic_ai").messages.OperatorText("last answer"),
        source=__import__("pydantic_ai").messages.OperatorSource(),
        scope="request",
        limit=limit,  # type: ignore[arg-type]
    )
    return MagicMock(
        output="partial answer", new_messages=MagicMock(return_value=[ModelRequest(parts=[part])])
    )


class TestWhyAnAnswerIsPartial:
    @pytest.mark.parametrize(
        ("limit", "reason"),
        [
            ("request_limit", PartialReason.REQUEST_LIMIT),
            ("tool_calls_limit", PartialReason.TOOL_CALLS_LIMIT),
        ],
    )
    def test_a_wrapped_up_run_names_the_limit(self, limit: str, reason: PartialReason) -> None:
        assert _partial_reason(_wrapped(limit)) is reason

    def test_a_run_that_was_not_wrapped_up_is_whole(self) -> None:
        whole = MagicMock(output="answer", new_messages=MagicMock(return_value=[]))

        assert _partial_reason(whole) is None

    async def test_the_batch_runner_stores_it_and_the_run_stays_completed(self) -> None:
        from tests.test_agent_runner import _prepared

        service = AgentRunnerService(_db())
        service.db.commit = AsyncMock()
        prepared = _prepared()
        prepared.built.agent.run = AsyncMock(return_value=_wrapped("request_limit"))

        async def finished(*args: object, **kwargs: object) -> object:
            prepared.run.status = kwargs["status"].value  # type: ignore[attr-defined]
            return prepared.run

        with (
            patch.object(service, "finish", new=AsyncMock(side_effect=finished)) as finish,
            patch.object(service.transcript, "record", new=AsyncMock()),
        ):
            segment = await service._run(
                prepared,
                user_prompt="work",
                said=None,
                message_history=None,
                deferred_tool_results=None,
            )

        assert segment.output == "partial answer"
        assert finish.await_args.kwargs["status"] is RunStatus.COMPLETED
        assert finish.await_args.kwargs["partial_reason"] is PartialReason.REQUEST_LIMIT

    async def test_the_chat_runner_stores_it_too(self) -> None:
        from tests.test_agent_chat import _agent_run, _Iteration, _prepared, _run, _runner
        from tests.test_agent_chat import _db as chat_db

        prepared = _prepared()
        result = _wrapped("tool_calls_limit")
        result.all_messages = MagicMock(return_value=[])
        agent_run = _agent_run("partial answer")
        agent_run.result = result
        prepared.built.agent.iter = MagicMock(return_value=_Iteration(agent_run))

        with _runner(prepared) as runner:
            turn = await _run(chat_db())

        assert turn.output == "partial answer"
        assert runner.finish.call_args.kwargs["status"] is RunStatus.COMPLETED
        assert runner.finish.call_args.kwargs["partial_reason"] is PartialReason.TOOL_CALLS_LIMIT

    async def test_a_parked_run_stores_no_reason(self) -> None:
        from tests.test_agent_chat import _agent_run, _Iteration, _prepared, _run, _runner
        from tests.test_agent_chat import _db as chat_db

        prepared = _prepared()
        result = _wrapped("request_limit")
        result.output = DeferredToolRequests(approvals=[ToolCallPart("send", {}, tool_call_id="c")])
        result.all_messages = MagicMock(return_value=[])
        agent_run = _agent_run("x")
        agent_run.result = result
        prepared.built.agent.iter = MagicMock(return_value=_Iteration(agent_run))

        with _runner(prepared) as runner:
            await _run(chat_db())

        assert runner.finish.call_args.kwargs["status"] is RunStatus.AWAITING_APPROVAL
        assert runner.finish.call_args.kwargs.get("partial_reason") is None


def test_the_harness_fields_budgets_carry_still_have_the_shape_we_read() -> None:
    """Pinned to the harness release: a change in what these hold fails here, loudly."""
    from collections import Counter
    from dataclasses import fields

    from pydantic_ai_harness.tool_budgets import ToolBudgets

    assert {"_calls", "_ran"} <= {each.name for each in fields(ToolBudgets)}
    budgets = ToolBudgets()
    assert isinstance(budgets._calls, Counter)
    assert type(budgets._ran) is dict


def test_per_tool_budgets_are_edited_with_the_tool_budget_widget() -> None:
    from app.agents.capabilities.run_limits._capability import RunLimitsConfig

    schema = RunLimitsConfig.model_json_schema()

    assert schema["properties"]["per_tool"]["x-widget"] == "tool-budgets"
