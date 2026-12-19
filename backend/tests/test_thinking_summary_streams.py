"""What a person sees of Claude's thinking summaries, on Anthropic and on Bedrock.

The streams are written from each provider's documented event shapes and played
through the real model classes, so nothing here reaches a provider. They measure
order, not time: how many model events pass before the first frame a person sees.
"""

import json
from typing import Any

import boto3
import httpx2
import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, ThinkingPart
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.bedrock import BedrockConverseModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.providers.bedrock import BedrockProvider
from pydantic_ai_harness.guardrails import GuardrailResult

from app.agents.capabilities.guardrails._capability import ScreenedStream
from app.agents.capabilities.thinking._capability import build_thinking
from app.services.run_stream import RunFrames

pytestmark = pytest.mark.anyio

SUMMARY = ["The user wants a total. ", "Add the two invoices."]
SECRET = "RVhBTVBMRS1FTkNSWVBURUQtUkVBU09OSU5H"
ANSWER = "The total is 30."


def _sse(events: list[tuple[str, dict[str, Any]]]) -> bytes:
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode()


def _anthropic_events() -> list[tuple[str, dict[str, Any]]]:
    usage = {"input_tokens": 12, "output_tokens": 1}
    message = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-4-5",
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": usage,
    }
    return [
        ("message_start", {"type": "message_start", "message": message}),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "thinking", "thinking": "", "signature": ""},
            },
        ),
        *[
            (
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "thinking_delta", "thinking": chunk},
                },
            )
            for chunk in SUMMARY
        ],
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "signature_delta", "signature": "c2lnbmVk"},
            },
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 1,
                "content_block": {"type": "redacted_thinking", "data": SECRET},
            },
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 1}),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 2,
                "content_block": {"type": "text", "text": ""},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 2,
                "delta": {"type": "text_delta", "text": ANSWER},
            },
        ),
        ("content_block_stop", {"type": "content_block_stop", "index": 2}),
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 40},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]


def _anthropic(sent: list[dict[str, Any]]) -> Model:
    def transport(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200,
            content=_sse(_anthropic_events()),
            headers={"content-type": "text/event-stream"},
        )

    provider = AnthropicProvider(
        api_key="offline-test",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(transport)),
    )
    return AnthropicModel("claude-sonnet-4-5", provider=provider)


class _Events(list[dict[str, Any]]):
    def close(self) -> None:
        pass


def _bedrock_events() -> _Events:
    return _Events(
        [
            {"messageStart": {"role": "assistant"}},
            *[
                {
                    "contentBlockDelta": {
                        "contentBlockIndex": 0,
                        "delta": {"reasoningContent": {"text": chunk}},
                    }
                }
                for chunk in SUMMARY
            ],
            {
                "contentBlockDelta": {
                    "contentBlockIndex": 0,
                    "delta": {"reasoningContent": {"signature": "c2lnbmVk"}},
                }
            },
            {"contentBlockStop": {"contentBlockIndex": 0}},
            {
                "contentBlockDelta": {
                    "contentBlockIndex": 1,
                    "delta": {"reasoningContent": {"redactedContent": SECRET.encode()}},
                }
            },
            {"contentBlockStop": {"contentBlockIndex": 1}},
            {"contentBlockDelta": {"contentBlockIndex": 2, "delta": {"text": ANSWER}}},
            {"contentBlockStop": {"contentBlockIndex": 2}},
            {"messageStop": {"stopReason": "end_turn"}},
            {"metadata": {"usage": {"inputTokens": 12, "outputTokens": 40, "totalTokens": 52}}},
        ]
    )


def _bedrock(sent: list[dict[str, Any]]) -> Model:
    client = boto3.client(
        "bedrock-runtime",
        region_name="us-east-1",
        aws_access_key_id="offline",
        aws_secret_access_key="offline",
    )

    def converse_stream(**params: Any) -> dict[str, Any]:
        sent.append(params)
        return {"stream": _bedrock_events(), "ResponseMetadata": {"RequestId": "req-1"}}

    client.converse_stream = converse_stream  # type: ignore[method-assign]
    return BedrockConverseModel(
        "us.anthropic.claude-sonnet-4-5-20250929-v1:0",
        provider=BedrockProvider(bedrock_client=client),
    )


async def _watch(
    model: Model, *extra: ScreenedStream
) -> tuple[list[tuple[str, dict[str, Any]]], RunFrames, ModelResponse]:
    frames: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        frames.append((kind, payload))

    agent = Agent(model, capabilities=[build_thinking(None), *extra])
    watcher = RunFrames(emit=emit)
    async with agent.iter("What do the two invoices add up to?") as run:
        await watcher.drive(run)
    assert run.result is not None
    response = run.result.all_messages()[-1]
    assert isinstance(response, ModelResponse)
    return frames, watcher, response


def _visible(frames: list[tuple[str, dict[str, Any]]]) -> list[tuple[str, str]]:
    return [
        (kind, payload["content"])
        for kind, payload in frames
        if kind in ("thinking_delta", "text_delta")
    ]


PROVIDERS = [
    pytest.param(_anthropic, id="anthropic"),
    pytest.param(_bedrock, id="bedrock"),
]


def _display(sent: dict[str, Any]) -> object:
    thinking = sent.get("thinking") or sent.get("additionalModelRequestFields", {}).get("thinking")
    return (thinking or {}).get("display")


@pytest.mark.parametrize("build", PROVIDERS)
async def test_a_thinking_agent_asks_for_summaries(build: Any) -> None:
    sent: list[dict[str, Any]] = []

    await _watch(build(sent))

    assert [_display(body) for body in sent] == ["summarized"]


@pytest.mark.parametrize("build", PROVIDERS)
async def test_the_summary_is_shown_as_it_streams_before_the_answer(build: Any) -> None:
    frames, _, _ = await _watch(build([]))

    visible = _visible(frames)
    assert visible == [*[("thinking_delta", chunk) for chunk in SUMMARY], ("text_delta", ANSWER)]
    first_visible = next(i for i, (kind, _) in enumerate(frames) if kind == "thinking_delta")
    kind, opened = frames[first_visible - 1]
    assert (kind, opened["part_type"]) == ("part_start", "ThinkingPart")
    assert _visible(frames[:first_visible]) == []


@pytest.mark.parametrize("build", PROVIDERS)
async def test_redacted_reasoning_is_never_shown_or_stored_but_kept_for_the_next_request(
    build: Any,
) -> None:
    frames, watcher, response = await _watch(build([]))

    assert SECRET not in json.dumps(frames)
    assert "c2lnbmVk" not in json.dumps(frames)
    assert watcher.timeline.thinking == "".join(SUMMARY)
    redacted = [
        part
        for part in response.parts
        if isinstance(part, ThinkingPart) and part.id in ("redacted_thinking", "redacted_content")
    ]
    assert [part.content for part in redacted] == [""]
    assert [part.signature for part in redacted] == [SECRET]


@pytest.mark.parametrize("build", PROVIDERS)
async def test_a_screened_run_shows_the_summary_only_once_it_is_whole(build: Any) -> None:
    frames, _, _ = await _watch(build([]), ScreenedStream(screen=lambda _: GuardrailResult.allow()))

    visible = _visible(frames)
    assert visible[0] == ("thinking_delta", "".join(SUMMARY))
    assert visible[-1] == ("text_delta", ANSWER)
