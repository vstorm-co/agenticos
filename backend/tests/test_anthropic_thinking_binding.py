"""A stale thinking block Anthropic refuses is dropped and the request sent again.

Claude Opus 5.6 binds each thinking block to the conversation prefix that made it.
When an MCP server drops out of a turn, the system prompt changes and Anthropic
answers the next request with a 400. Pydantic AI retries with
`prefix_mismatch_behavior='drop_block'` only for a model its profile marks as
binding, and 2.81 does not mark Opus 5.6, so the run failed.
"""

import json
from typing import Any

import httpx2 as httpx
import pytest
from pydantic_ai.messages import ModelRequest, TextPart, UserPromptPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.providers.anthropic import AnthropicProvider

from app.agents import model_resolver
from app.agents.model_resolver import ResolvedCredential, build_model
from app.core.secret_kinds import ApiKeySecret

pytestmark = pytest.mark.anyio

_STALE = {
    "type": "error",
    "error": {
        "type": "invalid_request_error",
        "message": "messages.7.content.0: Invalid `signature` in `thinking` block. The block is "
        "bound to a different conversation. Remove the block, or set "
        '`thinking.block_binding.prefix_mismatch_behavior` to "drop_block".',
    },
}


def _answer(model: str) -> dict[str, Any]:
    return {
        "id": "msg_offline",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": "done"}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        ("anthropic", "claude-opus-5-6"),
        ("anthropic", "claude-sonnet-5-6"),
        ("anthropic_compatible", "cc/claude-opus-5-6"),
    ],
)
async def test_a_stale_thinking_block_is_dropped_and_the_request_retried(
    monkeypatch: pytest.MonkeyPatch, provider: str, model: str
) -> None:
    sent: list[dict[str, Any]] = []

    def transport(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        if len(sent) == 1:
            return httpx.Response(400, json=_STALE)
        return httpx.Response(200, json=_answer(model))

    offline = AnthropicProvider(
        api_key="offline-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport)),
    )
    monkeypatch.setattr(model_resolver, "_build_provider", lambda *a: offline)
    credential = ResolvedCredential(
        provider=provider,
        secret=ApiKeySecret(api_key="sk-ant-test-abcd1234"),
        base_url="https://models.example" if provider == "anthropic_compatible" else None,
    )
    built = build_model(credential, model)

    with pytest.warns(Warning, match="rejected a replayed thinking block"):
        response = await built.request(
            [ModelRequest(parts=[UserPromptPart("Continue")])],
            {"max_tokens": 10},
            ModelRequestParameters(),
        )

    assert response.parts == [TextPart("done")]
    assert len(sent) == 2
    assert sent[1]["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}
