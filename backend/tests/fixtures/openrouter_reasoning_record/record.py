"""Record OpenRouter's answers to a reasoning echo: accepted, refused, resent.

Run from backend/:  uv run python <this file> <raw-output.json>

At most six requests, no client retries, and nothing is sent again on its own:
the first unexpected answer is written down and the script stops. The key is
read from OPENROUTER_API_KEY and is never printed or stored - request headers
are not recorded at all.
"""

import asyncio
import json
import os
import sys
from dataclasses import replace
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

import httpx2
from openai import AsyncOpenAI
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.openrouter import OpenRouterModel, OpenRouterModelSettings
from pydantic_ai.providers.openrouter import OpenRouterProvider
from pydantic_ai.tools import ToolDefinition

from app.agents.openrouter_model import refused_reasoning, without_latest_reasoning

MODEL = "anthropic/claude-opus-5.5"  # the model #3091 was seen on
SETTINGS: OpenRouterModelSettings = {
    "max_tokens": 8192,  # room for high-effort thinking before the tool call
    # Opus 5.5 thinks adaptively: a token budget is not honoured and a trivial
    # question gets no thinking at all, so ask for effort and a task needing it.
    "openrouter_reasoning": {"effort": "high", "enabled": True},
    # One upstream, so the recording says which provider answered what.
    "openrouter_provider": {"order": ["anthropic"], "allow_fallbacks": False},
}
PARAMS = ModelRequestParameters(
    function_tools=[
        ToolDefinition(
            name="answer",
            description="Give the verdict.",
            parameters_json_schema={
                "type": "object",
                "properties": {"verdict": {"type": "string", "enum": ["pass", "fail"]}},
                "required": ["verdict"],
            },
        )
    ],
    allow_text_output=True,
)
PROMPT = (
    "A student claims that 391 is a prime number. Check the claim step by step, "
    "then call the answer tool: pass if the claim is correct, fail if it is not."
)


class Recorder(httpx2.AsyncBaseTransport):
    """Keeps each exchange's request body and response; never the request headers."""

    def __init__(self) -> None:
        self.inner = httpx2.AsyncHTTPTransport()
        self.exchanges: list[dict[str, object]] = []
        self.label = ""

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await self.inner.handle_async_request(request)
        body = await response.aread()
        content_type = response.headers.get("content-type", "")
        self.exchanges.append(
            {
                "label": self.label,
                "request": {"path": request.url.path, "body": json.loads(request.content)},
                "response": {
                    "status": response.status_code,
                    "content_type": content_type,
                    "body": body.decode(),
                },
            }
        )
        # Decoded already: no content-encoding, so the caller does not decode twice.
        return httpx2.Response(
            response.status_code, headers={"content-type": content_type}, content=body
        )


def tampered(messages: list[ModelMessage]) -> list[ModelMessage]:
    """The last response's reasoning signatures with one character changed.

    The text stays as it arrived: Anthropic accepted changed text under a valid
    signature (recorded 2026-12-11), so the signature is what gets changed.
    """
    index, response = next(
        (i, m) for i, m in reversed(list(enumerate(messages))) if isinstance(m, ModelResponse)
    )

    def flip(signature: str) -> str:
        middle = len(signature) // 2
        swapped = "B" if signature[middle] == "A" else "A"  # still base64
        return signature[:middle] + swapped + signature[middle + 1 :]

    parts = [
        replace(p, signature=flip(p.signature))
        if isinstance(p, ThinkingPart) and p.signature
        else p
        for p in response.parts
    ]
    return [*messages[:index], replace(response, parts=parts), *messages[index + 1 :]]


def retried(response: ModelResponse) -> ModelRequest | None:
    """The validator's retry for the response's tool call, or None without one."""
    call_part = next((p for p in response.parts if isinstance(p, ToolCallPart)), None)
    if call_part is None:
        return None
    return ModelRequest(
        parts=[
            ToolReturnPart(
                tool_name="answer",
                content="Name the criterion you checked.",
                tool_call_id=call_part.tool_call_id,
                outcome="retried",
            )
        ]
    )


def described(response: ModelResponse) -> str:
    thinking = sum(isinstance(p, ThinkingPart) and bool(p.signature) for p in response.parts)
    kinds = ",".join(p.part_kind for p in response.parts)
    return f"accepted thinking={thinking} parts={kinds}"


async def record(recorder: Recorder, outcome: dict[str, str]) -> None:
    """Send the exchanges through `recorder`, noting each one's result in `outcome`."""
    client = AsyncOpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=os.environ["OPENROUTER_API_KEY"],
        http_client=httpx2.AsyncClient(transport=recorder, timeout=120),
        max_retries=0,
    )
    model = OpenRouterModel(MODEL, provider=OpenRouterProvider(openai_client=client))

    async def call(label: str, messages: list[ModelMessage], *, stream: bool) -> object:
        recorder.label = label
        try:
            if not stream:
                result = await model.request(messages, SETTINGS, PARAMS)
            else:
                async with model.request_stream(messages, SETTINGS, PARAMS) as response:
                    async for _ in response:
                        pass
                    result = response.get()
        except ModelHTTPError as error:
            outcome[label] = (
                f"{type(error).__name__} {error.status_code} "
                f"refused_reasoning={refused_reasoning(error)}"
            )
            return error
        outcome[label] = described(result)
        return result

    first = [ModelRequest(parts=[UserPromptPart(content=PROMPT)])]
    a1 = await call("a1_first_answer", first, stream=False)
    if not isinstance(a1, ModelResponse):
        return
    retry1 = retried(a1)
    if not any(isinstance(p, ThinkingPart) and p.signature for p in a1.parts) or retry1 is None:
        return  # nothing to echo; stop rather than ask again
    history = [*first, a1, retry1]

    # The natural path: a second retry echoes a2's answer, often several thinking blocks.
    a2 = await call("a2_echo_unchanged", history, stream=False)
    if isinstance(a2, ModelResponse) and (retry2 := retried(a2)) is not None:
        await call("a3_second_echo_unchanged", [*history, a2, retry2], stream=False)

    # The forced path: a changed signature, refused, then resent without reasoning.
    changed = tampered(history)
    b1 = await call("b1_signature_changed", changed, stream=False)
    if isinstance(b1, ModelResponse):
        return  # no refusal to record; stop
    await call("b2_signature_changed_stream", changed, stream=True)
    await call("b3_resend_without_reasoning_stream", without_latest_reasoning(changed), stream=True)


def main(out: Path) -> None:
    """Record, then write what was recorded even when a request failed on the way."""
    recorder = Recorder()
    outcome: dict[str, str] = {}
    try:
        asyncio.run(record(recorder, outcome))
    finally:
        recording = {
            "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "model": MODEL,
            "pydantic_ai_slim": version("pydantic-ai-slim"),
            "outcome": outcome,
            "exchanges": recorder.exchanges,
        }
        out.write_text(json.dumps(recording, indent=1))
        # Labels, statuses and part kinds only.
        sys.stdout.write(json.dumps(outcome, indent=1) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
