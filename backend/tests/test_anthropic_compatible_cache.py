"""A custom Anthropic-compatible endpoint caches the conversation without Anthropic's automatic breakpoint.

9router, in front of Anthropic, removes every breakpoint a request carries on its
system prompt, tools and messages, sets four of its own, and forwards the request's
top-level `cache_control` untouched. Anthropic refused the result with "A maximum
of 4 blocks with cache_control may be provided. Found 5." once a run called a tool.
"""

import json
from typing import Any

import httpx2 as httpx
import pytest
from pydantic_ai.messages import (
    CachePoint,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    SystemPromptPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import ToolDefinition

from app.agents import model_resolver
from app.agents.model_resolver import PROMPT_CACHE, ResolvedCredential, build_model
from app.agents.tool_call_id_charset import StrictToolCallIdModel
from app.core.secret_kinds import ApiKeySecret

pytestmark = pytest.mark.anyio

_ANSWER = {
    "id": "msg_offline",
    "type": "message",
    "role": "assistant",
    "model": "claude-haiku-5-5",
    "content": [{"type": "text", "text": "done"}],
    "stop_reason": "end_turn",
    "usage": {"input_tokens": 1, "output_tokens": 1},
}


def _tool_run() -> list[ModelMessage]:
    """A research run two tool calls in, a reminder cached in its first request."""
    return [
        ModelRequest(
            parts=[
                SystemPromptPart("You collect yesterday's news."),
                UserPromptPart(["Reminder: cite every source.", CachePoint(), "AI news yesterday"]),
            ]
        ),
        ModelResponse(parts=[ToolCallPart("search", {"q": "AI"}, tool_call_id="call_1")]),
        ModelRequest(parts=[ToolReturnPart("search", "ten results", tool_call_id="call_1")]),
        ModelResponse(parts=[ToolCallPart("search", {"q": "fintech"}, tool_call_id="call_2")]),
        ModelRequest(parts=[ToolReturnPart("search", "eight results", tool_call_id="call_2")]),
    ]


def _explicit(body: dict[str, Any]) -> list[str]:
    system = body.get("system")
    found = [
        f"system[{i}]"
        for i, block in enumerate(system if isinstance(system, list) else [])
        if "cache_control" in block
    ]
    found += [
        f"tools[{i}]" for i, tool in enumerate(body.get("tools", [])) if "cache_control" in tool
    ]
    found += [
        f"messages[{m}].content[{b}]"
        for m, message in enumerate(body["messages"])
        if isinstance(message["content"], list)
        for b, block in enumerate(message["content"])
        if "cache_control" in block
    ]
    return found


def _counted_by_anthropic_behind_9router(body: dict[str, Any]) -> int:
    """What Anthropic counts once 9router has replaced the request's own breakpoints.

    9router sets at most four of its own (the last system block, the last tool, the
    last assistant block and the final tool results) wherever the request had them,
    and leaves the top-level automatic one as it came.
    """
    return 4 + ("cache_control" in body)


async def _send(model: Model, settings: ModelSettings) -> dict[str, Any]:
    parameters = ModelRequestParameters(
        function_tools=[ToolDefinition(name="search", parameters_json_schema={"type": "object"})]
    )
    await model.request(_tool_run(), {"max_tokens": 10, **settings}, parameters)
    return _SENT.pop()


_SENT: list[dict[str, Any]] = []


def _offline_provider() -> AnthropicProvider:
    def transport(request: httpx.Request) -> httpx.Response:
        _SENT.append(json.loads(request.content))
        return httpx.Response(200, json=_ANSWER)

    return AnthropicProvider(
        api_key="offline-test",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(transport)),
    )


@pytest.fixture
def compatible(monkeypatch: pytest.MonkeyPatch) -> Model:
    monkeypatch.setattr(model_resolver, "_build_provider", lambda *a: _offline_provider())
    credential = ResolvedCredential(
        provider="anthropic_compatible",
        secret=ApiKeySecret(api_key="sk-test-abcd1234"),
        base_url="https://models.example",
    )
    return build_model(credential, "cc/claude-haiku-5-5")


async def test_a_tool_run_reaches_anthropic_through_9router_within_four_breakpoints(
    compatible: Model,
) -> None:
    direct = await _send(
        AnthropicModel("claude-haiku-5-5", provider=_offline_provider()),
        ModelSettings(**PROMPT_CACHE),
    )
    assert _counted_by_anthropic_behind_9router(direct) == 5, "the request Anthropic refused"

    body = await _send(compatible, ModelSettings(**PROMPT_CACHE))
    assert "cache_control" not in body
    assert _counted_by_anthropic_behind_9router(body) == 4


async def test_the_conversation_is_still_cached_where_the_endpoint_forwards_it_as_sent(
    compatible: Model,
) -> None:
    breakpoints = _explicit(await _send(compatible, ModelSettings(**PROMPT_CACHE)))
    assert len(breakpoints) <= 4
    assert breakpoints[0] == "system[0]" and breakpoints[1] == "tools[0]"
    last_message = len(_tool_run()) - 1
    assert breakpoints[-1].startswith(f"messages[{last_message}].")


async def test_a_profile_that_caches_only_the_prefix_still_does(compatible: Model) -> None:
    body = await _send(compatible, ModelSettings(cache={"messages": False}))
    assert "cache_control" not in body
    assert not any(
        point.startswith(f"messages[{len(_tool_run()) - 1}]") for point in _explicit(body)
    )


def test_anthropics_own_api_keeps_its_automatic_breakpoint() -> None:
    credential = ResolvedCredential(
        provider="anthropic", secret=ApiKeySecret(api_key="sk-ant-test-abcd1234")
    )
    model = build_model(credential, "claude-haiku-5-5")
    assert isinstance(model, StrictToolCallIdModel)
    assert isinstance(model.wrapped, AnthropicModel)
    assert model.profile.get("supports_auto_cache") is True
