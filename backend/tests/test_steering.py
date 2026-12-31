"""Adding to a run while it works (#2087): the words reach the model at its next request."""

from collections.abc import AsyncIterator
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic_ai import Agent, RetryModelRequest, RunContext
from pydantic_ai.capabilities import AbstractCapability, ModelFallback
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.tools import DeferredToolRequests, DeferredToolResults
from pydantic_ai_harness.detect_loops import LoopNudgePart

from app.agents.steering import STEER_PREFIX, Steering, SteeringInbox

pytestmark = pytest.mark.anyio


@dataclass
class _Deps:
    steering: SteeringInbox | None


def _said(messages: list[ModelMessage]) -> list[str]:
    return [
        str(part.content)
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart)
    ]


async def test_a_correction_sent_mid_run_is_read_at_the_next_step_and_kept():
    """The tool stands in for the person: it is mid-run when the correction arrives."""
    applied = AsyncMock()
    inbox = SteeringInbox(on_applied=applied, transcript={})
    seen: list[list[str]] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(_said(messages))
        if len(seen) == 1:
            return ModelResponse(
                parts=[ToolCallPart(tool_name="look_up", args={}, tool_call_id="lookup")]
            )
        return ModelResponse(parts=[TextPart(content="Using the EU numbers.")])

    agent = Agent(FunctionModel(model), deps_type=_Deps, capabilities=[Steering()])

    @agent.tool
    def look_up(ctx: RunContext[_Deps]) -> str:
        inbox.add("use the EU numbers")
        return "US: 10, EU: 12"

    result = await agent.run("what are the numbers", deps=_Deps(steering=inbox))

    assert not any("EU numbers" in text for text in seen[0])
    assert any("use the EU numbers" in text for text in seen[1])
    # In the history too, so the transcript and any later request keep it.
    assert any("use the EU numbers" in text for text in _said(result.all_messages()))
    applied.assert_awaited_once_with("use the EU numbers", None)
    assert inbox.transcript == {"lookup": ["use the EU numbers"]}
    assert inbox.delivered == ["use the EU numbers"]
    assert inbox.unapplied() == []


async def test_what_arrives_after_the_last_request_stays_unapplied():
    inbox = SteeringInbox()

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        inbox.add("too late")
        return ModelResponse(parts=[TextPart(content="done")])

    agent = Agent(FunctionModel(model), deps_type=_Deps, capabilities=[Steering()])
    await agent.run("go", deps=_Deps(steering=inbox))

    assert inbox.unapplied() == ["too late"]


async def test_a_run_nobody_can_steer_is_untouched():
    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[TextPart(content=" | ".join(_said(messages)))])

    agent = Agent(FunctionModel(model), deps_type=_Deps, capabilities=[Steering()])
    result = await agent.run("go", deps=_Deps(steering=None))

    assert result.output == "go"


def test_take_hands_each_message_over_once():
    inbox = SteeringInbox()
    inbox.add("a")
    inbox.add("b")

    assert [steer.text for steer in inbox.take()] == ["a", "b"]
    assert inbox.take() == []


def _request(messages: list[ModelMessage]) -> ModelRequestContext:
    return ModelRequestContext(
        model=TestModel(),
        messages=messages,
        model_settings=None,
        model_request_parameters=ModelRequestParameters(),
    )


async def test_a_resumed_provider_turn_is_not_written_into():
    """Its tail is a suspended response echoed back verbatim; adding to it corrupts it."""
    inbox = SteeringInbox()
    inbox.add("hold on")
    tail = ModelResponse(parts=[TextPart(content="half")])
    ctx = MagicMock(deps=_Deps(steering=inbox), messages=[tail])
    request = _request([tail])

    assert await Steering().before_model_request(ctx, request) is request
    assert inbox.unapplied() == ["hold on"]


async def test_a_correction_on_a_continued_history_is_one_of_the_run_s_new_messages():
    """A run given a history that ends in a request adds the correction after it, not into it."""
    inbox = SteeringInbox()
    inbox.add("shorter, please")
    stored = ModelRequest(parts=[UserPromptPart(content="write it")])
    seen: list[list[str]] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(_said(messages))
        return ModelResponse(parts=[TextPart(content="Short.")])

    agent = Agent(FunctionModel(model), deps_type=_Deps, capabilities=[Steering()])
    result = await agent.run(None, message_history=[stored], deps=_Deps(steering=inbox))

    assert [text.count("shorter, please") for text in seen[0]] == [0, 1]
    assert [_said([message]) for message in result.new_messages()] == [
        [f"{STEER_PREFIX}\n\nshorter, please"],
        [],
    ]
    assert stored.parts == [UserPromptPart(content="write it", timestamp=stored.parts[0].timestamp)]


@pytest.mark.security
@pytest.mark.parametrize("blocked", [False, True], ids=["redacted", "blocked"])
async def test_a_steer_meets_the_agents_input_guardrail(blocked: bool):
    """Review on #2062: a steer joins from the second request on, past where the
    harness's input edge looks, and reached the provider as typed."""
    from app.agents.capabilities.guardrails import (
        GuardrailBlocked,
        GuardrailsConfig,
        input_screen,
    )

    config = (
        GuardrailsConfig(blocked_keywords_in="salary")
        if blocked
        else GuardrailsConfig(redact_secrets_in=True)
    )
    inbox = SteeringInbox(screen=input_screen(config))
    seen: list[list[str]] = []
    steer = "her salary is 9000" if blocked else "use key sk-ant-api03-" + "x" * 90

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(_said(messages))
        if len(seen) == 1:
            return ModelResponse(parts=[ToolCallPart(tool_name="look_up", args={})])
        return ModelResponse(parts=[TextPart(content="done")])

    agent = Agent(FunctionModel(model), deps_type=_Deps, capabilities=[Steering()])

    @agent.tool
    def look_up(ctx: RunContext[_Deps]) -> str:
        inbox.add(steer)
        return "ok"

    if blocked:
        with pytest.raises(GuardrailBlocked):
            await agent.run("go", deps=_Deps(steering=inbox))
        assert len(seen) == 1
        assert inbox.delivered == []
    else:
        result = await agent.run("go", deps=_Deps(steering=inbox))
        assert not any(steer in text for text in seen[1])
        assert any("Added by the person" in text for text in seen[1])
        kept = [text for text in _said(result.all_messages()) if text.startswith(STEER_PREFIX)]
        assert kept == [f"{STEER_PREFIX}\n\n{inbox.delivered[0]}"]
        assert "sk-ant-api03-" not in str(result.all_messages())
        assert "sk-ant-api03-" not in inbox.delivered[0]


def test_a_spec_s_steers_are_screened_by_its_own_input_guardrail():
    """The runner reads the spec's guardrails binding: on, off, or absent."""
    from app.agents.spec import AgentSpec, CapabilityBindingSpec
    from app.services.agent_runner import input_screen_for

    guarded = AgentSpec(
        name="Ops",
        capabilities=[
            CapabilityBindingSpec(id="guardrails", config={"blocked_keywords_in": "salary"})
        ],
    )
    switched_off = AgentSpec(
        name="Ops",
        capabilities=[
            CapabilityBindingSpec(
                id="guardrails", enabled=False, config={"blocked_keywords_in": "salary"}
            )
        ],
    )

    assert input_screen_for(guarded) is not None
    assert input_screen_for(switched_off) is None
    assert input_screen_for(AgentSpec(name="Ops")) is None


def test_parallel_coding_listeners_route_corrections_without_consuming_each_others() -> None:
    inbox = SteeringInbox()
    with inbox.listen("api") as first, inbox.listen("web") as second:
        inbox.add("Use the EU numbers")
        assert first.unapplied() == second.unapplied() == []
        inbox.add("[session:api] Use Python")
        assert [item.text for item in first.take()] == ["Use Python"]
        assert second.unapplied() == []
        inbox.add("[session:web] Use TypeScript")
        assert second.unapplied() == ["Use TypeScript"]
        second.take()
    inbox.add("After both finished")
    assert first.unapplied() == second.unapplied() == []
    assert len(inbox.unapplied()) == 4


def test_one_coding_listener_gets_unaddressed_and_buffered_corrections() -> None:
    inbox = SteeringInbox()
    inbox.add("Buffered")
    inbox.add("[session:api] Already addressed")
    inbox.add("[session:web] For web only")
    inbox.add("[session:invalid")
    inbox.add("[session:api]")
    with inbox.listen("api") as listener:
        assert listener.unapplied() == [
            "Buffered",
            "Already addressed",
            "[session:invalid",
            "[session:api]",
        ]
        listener.take()
        inbox.add("Continue")
        assert listener.unapplied() == ["Continue"]


def test_a_second_parallel_listener_does_not_take_an_unaddressed_buffer() -> None:
    inbox = SteeringInbox()
    inbox.add("For the parent")
    with inbox.listen("api"), inbox.listen("web") as second:
        assert second.unapplied() == []


async def test_durable_additions_are_polled_and_screened_once_before_the_model_request():
    from app.agents.capabilities.guardrails import GuardrailsConfig, input_screen
    from app.agents.deps import AgentDeps

    raw = "use key sk-ant-api03-" + "x" * 90
    poll = MagicMock(return_value=nullcontext([raw]))
    screen = MagicMock(wraps=input_screen(GuardrailsConfig(redact_secrets_in=True)))
    inbox = SteeringInbox(poll=poll, screen=screen)
    deps = AgentDeps(steering=inbox)
    last = ModelRequest(parts=[UserPromptPart(content="read the document")])
    ctx = MagicMock(deps=deps, messages=[last])
    request = _request([last])

    assert await Steering().before_model_request(ctx, request) is request
    poll.assert_called_once_with(deps)
    screen.assert_called_once_with(raw)
    (enqueued,), _ = ctx.enqueue.call_args
    assert raw not in enqueued
    assert enqueued.startswith(STEER_PREFIX)
    assert inbox.delivered == [enqueued.removeprefix(f"{STEER_PREFIX}\n\n")]


def _steers(messages: list[ModelMessage]) -> int:
    return sum(text.count("use the EU numbers") for text in _said(messages))


def _sequence(messages: list[ModelMessage]) -> list[str]:
    """Tool calls, returns and corrections in the order the history holds them."""
    order: list[str] = []
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolCallPart):
                order.append(f"call:{part.tool_call_id}")
            elif isinstance(part, ToolReturnPart):
                order.append(f"return:{part.tool_call_id}")
            elif isinstance(part, UserPromptPart) and str(part.content).startswith(STEER_PREFIX):
                order.append("steer")
    return order


async def test_a_correction_reaches_each_later_request_once_after_the_return_it_followed():
    inbox = SteeringInbox(transcript={})
    seen: list[list[ModelMessage]] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(messages)
        if len(seen) < 3:
            return ModelResponse(
                parts=[ToolCallPart(tool_name="look_up", args={}, tool_call_id=f"l{len(seen)}")]
            )
        return ModelResponse(parts=[TextPart(content="done")])

    agent = Agent(FunctionModel(model), deps_type=_Deps, capabilities=[Steering()])

    @agent.tool_plain
    def look_up() -> str:
        if not inbox.delivered:
            inbox.add("use the EU numbers")
        return "numbers"

    result = await agent.run("go", deps=_Deps(steering=inbox))

    assert [_steers(messages) for messages in seen] == [0, 1, 1]
    assert _sequence(seen[2]) == ["call:l1", "return:l1", "steer", "call:l2", "return:l2"]
    assert _steers(result.all_messages()) == _steers(result.new_messages()) == 1
    assert inbox.transcript == {"l1": ["use the EU numbers"]}


@pytest.mark.parametrize(
    "config",
    [
        {"strategy": "sliding_window", "keep_messages": 2},
        {"strategy": "clear_tool_results", "keep_tool_pairs": 0},
    ],
    ids=["sliding_window", "clear_tool_results"],
)
async def test_a_correction_survives_a_compaction_on_the_step_it_lands(config: dict[str, object]):
    from app.agents.capabilities.compaction import CompactionConfig, build_strategy

    inbox = SteeringInbox()
    seen: list[list[ModelMessage]] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(messages)
        if len(seen) == 1:
            return ModelResponse(
                parts=[ToolCallPart(tool_name="look_up", args={}, tool_call_id="l1")]
            )
        return ModelResponse(parts=[TextPart(content="done")])

    agent = Agent(
        FunctionModel(model),
        deps_type=_Deps,
        capabilities=[Steering(), build_strategy(CompactionConfig.model_validate(config))],
    )

    @agent.tool
    def look_up(ctx: RunContext[_Deps]) -> str:
        inbox.add("use the EU numbers")
        ctx.request_compaction()
        return "numbers"

    result = await agent.run("go", deps=_Deps(steering=inbox))

    assert _steers(seen[1]) == 1
    assert _sequence(seen[1])[-1] == "steer"
    calls = [item for item in _sequence(seen[1]) if item.startswith("call:")]
    returns = [item for item in _sequence(seen[1]) if item.startswith("return:")]
    assert [item.removeprefix("call:") for item in calls] == [
        item.removeprefix("return:") for item in returns
    ]
    assert _steers(result.all_messages()) == 1


async def test_a_correction_before_an_approval_park_is_kept_once_across_the_resume():
    inbox = SteeringInbox()
    seen: list[list[ModelMessage]] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(messages)
        if len(seen) == 1:
            return ModelResponse(
                parts=[ToolCallPart(tool_name="look_up", args={}, tool_call_id="l1")]
            )
        if len(seen) == 2:
            return ModelResponse(parts=[ToolCallPart(tool_name="send", args={}, tool_call_id="s1")])
        return ModelResponse(parts=[TextPart(content="sent")])

    agent = Agent(
        FunctionModel(model),
        deps_type=_Deps,
        output_type=[str, DeferredToolRequests],
        capabilities=[Steering()],
    )

    @agent.tool_plain
    def look_up() -> str:
        inbox.add("use the EU numbers")
        return "numbers"

    @agent.tool_plain(requires_approval=True)
    def send() -> str:
        return "sent"

    parked = await agent.run("go", deps=_Deps(steering=inbox))
    assert isinstance(parked.output, DeferredToolRequests)
    assert _sequence(parked.all_messages()) == [
        "call:l1",
        "return:l1",
        "steer",
        "call:s1",
    ]
    inbox.add("too late for the parked run")

    resumed = await agent.run(
        message_history=parked.all_messages(),
        deferred_tool_results=DeferredToolResults(approvals={"s1": True}),
        deps=_Deps(steering=SteeringInbox()),
    )

    assert resumed.output == "sent"
    assert _steers(seen[2]) == 1
    assert _steers(resumed.new_messages()) == 0
    assert _steers(resumed.all_messages()) == 1
    assert inbox.unapplied() == ["too late for the parked run"]


@pytest.mark.parametrize("streamed", [False, True], ids=["run", "stream"])
async def test_a_fallback_attempt_carries_the_correction_once(streamed: bool):
    from app.agents.model_fallback import FALLBACK_ON

    applied = AsyncMock()
    inbox = SteeringInbox(on_applied=applied, transcript={})
    attempts: list[tuple[str, int]] = []

    def primary(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        attempts.append(("primary", _steers(messages)))
        if _steers(messages):
            raise ModelHTTPError(503, "primary")
        return ModelResponse(parts=[ToolCallPart(tool_name="look_up", args={}, tool_call_id="l1")])

    async def primary_stream(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str | DeltaToolCalls]:
        attempts.append(("primary", _steers(messages)))
        if _steers(messages):
            raise ModelHTTPError(503, "primary")
        yield {0: DeltaToolCall(name="look_up", json_args="{}", tool_call_id="l1")}

    def fallback(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        attempts.append(("fallback", _steers(messages)))
        return ModelResponse(parts=[TextPart(content="EU numbers")])

    async def fallback_stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
        attempts.append(("fallback", _steers(messages)))
        yield "EU numbers"

    agent = Agent(
        FunctionModel(primary, stream_function=primary_stream),
        deps_type=_Deps,
        capabilities=[
            Steering(),
            ModelFallback(
                FunctionModel(fallback, stream_function=fallback_stream),
                fallback_on=FALLBACK_ON,
            ),
        ],
    )

    @agent.tool_plain
    def look_up() -> str:
        inbox.add("use the EU numbers")
        return "numbers"

    if streamed:
        async with agent.iter("go", deps=_Deps(steering=inbox)) as run:
            async for node in run:
                if Agent.is_model_request_node(node):
                    async with node.stream(run.ctx) as stream:
                        async for _event in stream:
                            pass
        assert run.result is not None
        result = run.result
    else:
        result = await agent.run("go", deps=_Deps(steering=inbox))

    assert attempts == [("primary", 0), ("primary", 1), ("fallback", 1)]
    assert _steers(result.all_messages()) == _steers(result.new_messages()) == 1
    applied.assert_awaited_once_with("use the EU numbers", None)
    assert inbox.transcript == {"l1": ["use the EU numbers"]}


async def test_a_correction_and_a_loop_warning_on_one_request_keep_their_order():
    from app.agents.deps import AgentDeps
    from app.agents.loop_guard import LoopGuard
    from app.agents.spec import LoopGuardSpec

    inbox = SteeringInbox()
    seen: list[list[ModelMessage]] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(messages)
        if any(
            "change your approach" in str(getattr(part, "content", "")).lower()
            for message in messages
            for part in message.parts
        ):
            return ModelResponse(parts=[TextPart(content="done")])
        return ModelResponse(parts=[ToolCallPart("search", {"q": "same"})])

    agent = Agent[AgentDeps, str](
        FunctionModel(model),
        capabilities=[
            Steering(),
            LoopGuard.for_spec(LoopGuardSpec(repeats=2, cycles=2)),
        ],
    )

    @agent.tool_plain
    def search(q: str) -> str:
        if len(seen) == 2:
            inbox.add("use the EU numbers")
        return "nothing"

    result = await agent.run("go", deps=AgentDeps(steering=inbox))

    assert (
        sum(
            isinstance(part, LoopNudgePart)
            for message in result.all_messages()
            for part in message.parts
        )
        == 1
    )
    warned = seen[-1]
    spoken = [
        "steer" if text.startswith(STEER_PREFIX) else "warning" for text in _said(warned[-1:])
    ]
    assert spoken == ["steer", "warning"]
    assert _steers(warned) == 1
    assert len([part for part in warned[-1].parts if isinstance(part, UserPromptPart)]) == 2


@pytest.mark.parametrize("streamed", [False, True], ids=["run", "stream"])
async def test_a_replaced_response_s_next_attempt_carries_the_correction_once(streamed: bool):
    """A rejected or failed attempt runs the same request again; the correction is not re-enqueued."""

    def first_steered(request_context: ModelRequestContext) -> bool:
        return bool(_steers(request_context.messages)) and request_context.attempt == 1

    @dataclass
    class _RejectFirstOnTheSteeredStep(AbstractCapability[Any]):
        async def after_model_request(
            self,
            ctx: RunContext[Any],
            *,
            request_context: ModelRequestContext,
            response: ModelResponse,
        ) -> ModelResponse:
            if not request_context.streaming and first_steered(request_context):
                raise RetryModelRequest()
            return response

        async def on_model_request_error(
            self,
            ctx: RunContext[Any],
            *,
            request_context: ModelRequestContext,
            error: Exception,
        ) -> ModelResponse:
            if first_steered(request_context):
                raise RetryModelRequest()
            raise error

    applied = AsyncMock()
    inbox = SteeringInbox(on_applied=applied)
    attempts: list[int] = []

    def answer(messages: list[ModelMessage]) -> ModelResponse:
        attempts.append(_steers(messages))
        if len(attempts) == 1:
            return ModelResponse(
                parts=[ToolCallPart(tool_name="look_up", args={}, tool_call_id="l1")]
            )
        return ModelResponse(parts=[TextPart(content="EU numbers")])

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return answer(messages)

    async def stream(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str | DeltaToolCalls]:
        response = answer(messages)
        if attempts == [0, 1]:
            raise ModelHTTPError(503, "flaky")
        for part in response.parts:
            if isinstance(part, ToolCallPart):
                yield {
                    0: DeltaToolCall(
                        name=part.tool_name, json_args="{}", tool_call_id=part.tool_call_id
                    )
                }
            elif isinstance(part, TextPart):
                yield part.content

    agent = Agent(
        FunctionModel(respond, stream_function=stream),
        deps_type=_Deps,
        capabilities=[Steering(), _RejectFirstOnTheSteeredStep()],
    )

    @agent.tool_plain
    def look_up() -> str:
        inbox.add("use the EU numbers")
        return "numbers"

    if streamed:
        async with agent.iter("go", deps=_Deps(steering=inbox)) as run:
            async for node in run:
                if Agent.is_model_request_node(node):
                    async with node.stream(run.ctx) as events:
                        async for _event in events:
                            pass
        assert run.result is not None
        result = run.result
    else:
        result = await agent.run("go", deps=_Deps(steering=inbox))

    assert attempts == [0, 1, 1]
    assert _steers(result.all_messages()) == _steers(result.new_messages()) == 1
    applied.assert_awaited_once_with("use the EU numbers", None)
