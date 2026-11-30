"""A credential typed into a chat reaches neither the model nor a later turn's history.

Whatever the agent's guardrail says: every question is cleared of secrets, and a
turn stored before that was so is cleared when it is replayed.
"""

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.agents.capabilities.guardrails import secrets_screen
from app.agents.spec import AgentSpec, CapabilityBindingSpec
from app.core.redaction import scrubbed, without_secrets
from app.services.agent_runner import input_screen_for
from app.services.message_history import build_message_history
from app.services.screened_replay import screen_history

pytestmark = pytest.mark.anyio

KEY = "sk-ant-api03-ABCDEFGHIJKLMNOPQR"


def _prompts(messages: list[ModelMessage]) -> str:
    return " ".join(
        str(part.content)
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart)
    )


@pytest.mark.security
async def test_a_pasted_key_reaches_the_model_redacted_without_a_guardrail() -> None:
    seen: list[str] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(_prompts(messages))
        return ModelResponse(parts=[TextPart("ok")])

    agent: Agent = Agent(model=FunctionModel(model), capabilities=[secrets_screen()])
    await agent.run(f"deploy with {KEY}")

    assert seen and KEY not in seen[0]
    assert "[redacted" in seen[0]


@pytest.mark.security
@pytest.mark.parametrize(
    "spec",
    [
        AgentSpec(name="Ops"),
        AgentSpec(
            name="Ops",
            capabilities=[
                CapabilityBindingSpec(id="guardrails", config={"redact_secrets_in": False})
            ],
        ),
    ],
    ids=["no-guardrail", "switched-off"],
)
def test_a_raw_turn_from_before_is_redacted_on_replay(spec: AgentSpec) -> None:
    history = build_message_history(
        [
            {"role": "user", "content": f"the key is {KEY}"},
            {"role": "assistant", "content": "Noted."},
        ]
    )

    replayed = screen_history(history, input_screen_for(spec))

    assert KEY not in _prompts(replayed)
    assert "Noted." in str(replayed)


@pytest.mark.security
def test_a_prompt_s_words_are_cleared_and_its_pictures_kept() -> None:
    picture = object()

    assert without_secrets(f"use {KEY}") == scrubbed(f"use {KEY}")
    cleared = without_secrets([f"use {KEY}", picture])
    assert isinstance(cleared, list)
    assert KEY not in str(cleared[0]) and cleared[1] is picture
    assert scrubbed("nothing to hide") == "nothing to hide"
