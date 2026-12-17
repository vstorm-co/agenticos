"""A correction stored as its own request reaches every provider as the old shape did.

`Steering` enqueues a correction, so a run's history keeps it as a request of its
own after the one it arrived with. Older histories hold it inside that request.
Both are replayed here through the real Anthropic, OpenAI and OpenRouter models
over an `httpx2.MockTransport`, and must put the same body on the wire. The new
shape is read back from stored JSON with the loader the runner uses, so a history
written by this version also loads on a version that only wrote the old shape.
"""

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.providers.openrouter import OpenRouterProvider

from app.agents.openrouter_model import ReasoningResendOpenRouterModel
from app.agents.steering import STEER_PREFIX

pytestmark = pytest.mark.anyio

STEER = f"{STEER_PREFIX}\n\nuse the EU numbers"
_STAMP = "2026-12-16T09:00:00Z"


def _stored(*, own_request: bool) -> list[dict[str, Any]]:
    """A parked run's history as a stored row holds it."""
    returned = {
        "part_kind": "tool-return",
        "tool_name": "look_up",
        "content": "US: 10, EU: 12",
        "tool_call_id": "lookup",
        "timestamp": _STAMP,
    }
    steer = {"part_kind": "user-prompt", "content": STEER, "timestamp": _STAMP}
    tail = (
        [
            {"kind": "request", "parts": [returned]},
            {"kind": "request", "parts": [steer]},
        ]
        if own_request
        else [{"kind": "request", "parts": [returned, steer]}]
    )
    return [
        {
            "kind": "request",
            "parts": [{"part_kind": "user-prompt", "content": "the numbers?", "timestamp": _STAMP}],
        },
        {
            "kind": "response",
            "parts": [
                {
                    "part_kind": "tool-call",
                    "tool_name": "look_up",
                    "args": {},
                    "tool_call_id": "lookup",
                }
            ],
            "timestamp": _STAMP,
        },
        *tail,
    ]


def _anthropic_answer() -> dict[str, Any]:
    return {
        "id": "msg_offline",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "content": [{"type": "text", "text": "EU: 12"}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


def _chat_answer() -> dict[str, Any]:
    return {
        "provider": "Anthropic",
        "id": "chatcmpl-offline",
        "object": "chat.completion",
        "created": 0,
        "model": "offline",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "EU: 12"},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def _anthropic(client: httpx2.AsyncClient) -> Model:
    return AnthropicModel(
        "claude-sonnet-5-5", provider=AnthropicProvider(api_key="offline", http_client=client)
    )


def _openai(client: httpx2.AsyncClient) -> Model:
    return OpenAIChatModel("gpt-5", provider=OpenAIProvider(api_key="offline", http_client=client))


def _openrouter(client: httpx2.AsyncClient) -> Model:
    return ReasoningResendOpenRouterModel(
        "anthropic/claude-opus-5.5",
        provider=OpenRouterProvider(api_key="sk-or-offline", http_client=client),
    )


_PROVIDERS: dict[
    str, tuple[Callable[[httpx2.AsyncClient], Model], Callable[[], dict[str, Any]]]
] = {
    "anthropic": (_anthropic, _anthropic_answer),
    "openai": (_openai, _chat_answer),
    "openrouter": (_openrouter, _chat_answer),
}


async def _sent(provider: str, history: list[ModelMessage]) -> list[dict[str, Any]]:
    build, answer = _PROVIDERS[provider]
    bodies: list[dict[str, Any]] = []

    def transport(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=answer())

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(transport)) as client:
        await Agent(build(client), model_settings={"max_tokens": 10}).run(
            None, message_history=history
        )
    [body] = bodies
    return body["messages"]


@pytest.mark.parametrize("provider", sorted(_PROVIDERS))
async def test_a_correction_of_its_own_reaches_the_provider_as_one_inside_the_request(
    provider: str,
) -> None:
    own = ModelMessagesTypeAdapter.validate_python(_stored(own_request=True))
    inside = ModelMessagesTypeAdapter.validate_python(_stored(own_request=False))

    sent = await _sent(provider, own)

    assert sent == await _sent(provider, inside)
    assert json.dumps(sent).count("use the EU numbers") == 1
    roles = [message["role"] for message in sent if message["role"] != "system"]
    if provider == "anthropic":
        assert roles == ["user", "assistant", "user"]
    else:
        assert roles == ["user", "assistant", "tool", "user"]
