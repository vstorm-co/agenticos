"""A completed delegate's answer says why it is partial, on the row the runner writes for it."""

from typing import Any

import pytest
from pydantic_ai import Agent as PydanticAgent
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.tools import DeferredToolRequests
from pydantic_ai_harness import WrapUpAtLimits

from app.agents.capabilities.completion_check._capability import RunGoal
from app.agents.subagent_runtime import ResolvedSubagent
from app.db.models.agent_run import PartialReason
from tests.test_subagents_capability import (
    Pinging,
    Recorder,
    a_capability,
    a_context,
    a_runtime,
    delegate_to,
)

pytestmark = pytest.mark.anyio


def _model() -> FunctionModel:
    def respond(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if (info.model_settings or {}).get("tool_choice") == "none":
            return ModelResponse(parts=[TextPart("what I have")])
        return ModelResponse(parts=[ToolCallPart("ping", {})])

    return FunctionModel(respond)


def _delegate(
    capabilities: list[Any], *, max_steps: int | None = None, plain: bool = False
) -> ResolvedSubagent:
    def build() -> PydanticAgent[Any, Any]:
        pinging = Pinging()
        pinging.id = "pinging"
        model = (
            FunctionModel(lambda *_: ModelResponse(parts=[TextPart("done")])) if plain else _model()
        )
        return PydanticAgent(
            model,
            output_type=[str, DeferredToolRequests],
            capabilities=[pinging, *capabilities],
        )

    return ResolvedSubagent(
        name="researcher", description="Researches.", build=build, max_steps=max_steps
    )


class TestADelegatesPartialReason:
    async def test_a_delegate_that_wrapped_up_at_its_step_limit_says_so(self) -> None:
        recorder = Recorder()
        capability = a_capability(
            a_runtime(_delegate([WrapUpAtLimits()], max_steps=3), record=recorder)
        )

        await delegate_to(capability, a_context())

        (outcome,) = recorder.outcomes
        assert outcome.status == "completed"
        assert outcome.partial_reason is PartialReason.REQUEST_LIMIT

    async def test_a_delegate_whose_verification_gave_up_says_unverified(self) -> None:
        recorder = Recorder()
        runtime = a_runtime(_delegate([], plain=True), record=recorder)
        goal = RunGoal(goal="x", judge=None, live=runtime.stash.live)
        runtime.subagents = (_delegate([goal], plain=True),)
        capability = a_capability(runtime)

        await delegate_to(capability, a_context())

        (outcome,) = recorder.outcomes
        assert outcome.partial_reason is PartialReason.UNVERIFIED

    async def test_the_cause_wins_when_both_apply(self) -> None:
        recorder = Recorder()
        runtime = a_runtime(_delegate([], plain=True), record=recorder)
        goal = RunGoal(goal="x", judge=None, live=runtime.stash.live)
        runtime.subagents = (_delegate([WrapUpAtLimits(), goal], max_steps=3),)

        await delegate_to(a_capability(runtime), a_context())

        (outcome,) = recorder.outcomes
        assert outcome.partial_reason is PartialReason.REQUEST_LIMIT

    async def test_a_whole_answer_has_no_reason(self) -> None:
        recorder = Recorder()
        capability = a_capability(a_runtime(_delegate([], plain=True), record=recorder))

        await delegate_to(capability, a_context())

        (outcome,) = recorder.outcomes
        assert outcome.partial_reason is None

    async def test_a_failed_delegate_carries_none(self) -> None:
        recorder = Recorder()
        capability = a_capability(a_runtime(_delegate([], max_steps=1), record=recorder))

        with pytest.raises(Exception, match="request_limit"):
            await delegate_to(capability, a_context())

        (outcome,) = recorder.outcomes
        assert outcome.status == "failed"
        assert outcome.partial_reason is None
