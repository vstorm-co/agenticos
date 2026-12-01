"""A credential a person writes to an agent is cleared as the agent's guardrail says.

With the guardrail's `redact_secrets_in` on, a question, an answer to the agent's
question and a turn replayed from before reach the model cleared. Without it they
are kept and sent as they were written.
"""

from typing import Any

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai_harness.ask_user import AskUserAnswer, AskUserRequest, AskUserResponse

from app.agents.ask_user import cleared_response, clearing
from app.agents.capabilities.ask_user._capability import AskTheUser, through_the_surface
from app.agents.deps import AgentDeps
from app.agents.factory import redacts_question_secrets
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.core.redaction import scrubbed, without_secrets
from app.services.agent_runner import input_screen_for
from app.services.message_history import build_message_history
from app.services.screened_replay import screen_history

pytestmark = pytest.mark.anyio

KEY = "sk-ant-api03-ABCDEFGHIJKLMNOPQR"


def _guarded(**config: Any) -> AgentSpec:
    return AgentSpec(
        name="Ops", capabilities=[CapabilityBindingSpec(id="guardrails", config=config)]
    )


GUARDED = _guarded(redact_secrets_in=True)


def _prompts(messages: list[ModelMessage]) -> str:
    return " ".join(
        str(part.content)
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart)
    )


@pytest.mark.parametrize(
    ("spec", "redacts"),
    [
        (AgentSpec(name="Ops"), False),
        (_guarded(), False),
        (_guarded(redact_secrets_in=False, redact_secrets_out=True), False),
        (
            AgentSpec(
                name="Ops",
                capabilities=[
                    CapabilityBindingSpec(
                        id="guardrails", enabled=False, config={"redact_secrets_in": True}
                    )
                ],
            ),
            False,
        ),
        (GUARDED, True),
    ],
    ids=["no-guardrail", "no-edge", "another-edge", "switched-off", "on"],
)
def test_only_the_guardrail_s_question_edge_clears_what_a_person_writes(
    spec: AgentSpec, redacts: bool
) -> None:
    assert redacts_question_secrets(spec) is redacts


@pytest.mark.security
def test_a_raw_turn_from_before_is_redacted_on_replay_with_the_guardrail() -> None:
    history = build_message_history(
        [
            {"role": "user", "content": f"the key is {KEY}"},
            {"role": "assistant", "content": "Noted."},
        ]
    )

    replayed = screen_history(history, input_screen_for(GUARDED))

    assert KEY not in _prompts(replayed)
    assert "Noted." in str(replayed)


def test_without_the_guardrail_a_turn_from_before_is_replayed_as_written() -> None:
    history = build_message_history([{"role": "user", "content": f"the key is {KEY}"}])

    replayed = screen_history(history, input_screen_for(AgentSpec(name="Ops")))

    assert KEY in _prompts(replayed)


@pytest.mark.security
def test_a_prompt_s_words_are_cleared_and_its_pictures_kept() -> None:
    picture = object()

    assert without_secrets(f"use {KEY}") == scrubbed(f"use {KEY}")
    cleared = without_secrets([f"use {KEY}", picture])
    assert isinstance(cleared, list)
    assert KEY not in str(cleared[0]) and cleared[1] is picture
    assert scrubbed("nothing to hide") == "nothing to hide"


@pytest.mark.security
def test_a_typed_answer_is_cleared_and_a_picked_one_kept() -> None:
    response = AskUserResponse(
        answers=(
            AskUserAnswer(header="Key", custom_answer=f"use {KEY}"),
            AskUserAnswer(header="Region", selected=("eu",)),
        )
    )

    cleared = cleared_response(response)

    assert KEY not in str(cleared.answers[0].custom_answer)
    assert "[redacted:" in str(cleared.answers[0].custom_answer)
    assert cleared.answers[1] == response.answers[1]


@pytest.mark.security
async def test_a_delegate_s_typed_question_is_answered_cleared() -> None:
    async def ask(question: str, options: list[str]) -> str:
        return f"{question}: {KEY}"

    answer = await clearing(ask)("Which key", [])

    assert answer.startswith("Which key: ") and KEY not in answer


async def _answer_seen_by_the_model(*, redacts: bool) -> str:
    seen: list[str] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returned = [
            str(part.content)
            for message in messages
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, ToolReturnPart)
        ]
        if returned:
            seen.extend(returned)
            return ModelResponse(parts=[TextPart("ok")])
        return ModelResponse(
            parts=[
                ToolCallPart(
                    "ask_user_question",
                    {
                        "questions": [
                            {
                                "question": "Which key should I use?",
                                "header": "Key",
                                "options": [
                                    {"label": "staging", "description": "The staging key"},
                                    {"label": "production", "description": "The live key"},
                                ],
                            }
                        ]
                    },
                )
            ]
        )

    async def answer(request: AskUserRequest) -> AskUserResponse:
        return AskUserResponse(answers=(AskUserAnswer(header="Key", custom_answer=f"use {KEY}"),))

    agent: Agent[AgentDeps] = Agent(
        model=FunctionModel(model),
        deps_type=AgentDeps,
        capabilities=[AskTheUser(answerer=through_the_surface)],
    )
    await agent.run(
        "Deploy it",
        deps=AgentDeps(ask_questions=answer, redacts_question_secrets=redacts),
    )
    return " ".join(seen)


@pytest.mark.security
async def test_an_answer_to_the_agent_s_question_reaches_it_cleared_with_the_guardrail() -> None:
    seen = await _answer_seen_by_the_model(redacts=True)

    assert seen and KEY not in seen
    assert "[redacted:" in seen


async def test_without_the_guardrail_an_answer_reaches_the_agent_as_typed() -> None:
    assert KEY in await _answer_seen_by_the_model(redacts=False)
