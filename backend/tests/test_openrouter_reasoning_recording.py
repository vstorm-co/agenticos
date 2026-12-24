"""Replay OpenRouter responses recorded with Pydantic AI 2.77 on the installed SDK.

`fixtures/openrouter_reasoning_resend_2_77.json` holds six exchanges with
`anthropic/claude-opus-5.5` served by Anthropic, recorded on 2026-12-11
and redacted for #4018 (source revision 35a20d56f1):

- a1-a3: an answer with signed reasoning, echoed back unchanged by one and then
  two output-validator retries - all accepted;
- b1/b2: the same echo with one character of the signature changed - refused
  with 400 "Invalid `signature` in `thinking` block", as a whole JSON answer
  before any stream event;
- b3: that request resent without the latest reasoning, streamed - accepted.

Each test runs against the upstream `OpenRouterModel` and our
`ReasoningResendOpenRouterModel` where both apply, so a difference between them
is the adapter's doing. The resend tests use the recorded signature refusal as
it came and, since the refusal #3091 saw ("cannot be modified") did not recur,
the recorded envelope with that wording.
"""

import copy
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest
from pydantic_ai.exceptions import ModelRequestRejectedError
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

from app.agents.openrouter_cost import OpenRouterCostModel
from app.agents.openrouter_model import ReasoningResendOpenRouterModel, refused_reasoning

pytestmark = pytest.mark.anyio

RECORDING = json.loads(
    (Path(__file__).parent / "fixtures" / "openrouter_reasoning_resend_2_77.json").read_text()
)
EXCHANGES = {exchange["label"]: exchange for exchange in RECORDING["exchanges"]}
MODEL = RECORDING["model"]

# What record.py sent, so the replayed requests can be compared with the recorded ones.
SETTINGS: OpenRouterModelSettings = {
    "max_tokens": 8192,
    "openrouter_reasoning": {"effort": "high", "enabled": True},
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
MODIFIED_REFUSAL = (
    "messages.1.content.1: `thinking` or `redacted_thinking` blocks in the latest "
    "assistant message cannot be modified. These blocks must remain as they were in "
    "the original response."
)

MODELS = [
    pytest.param(OpenRouterModel, id="upstream"),
    pytest.param(ReasoningResendOpenRouterModel, id="adapter"),
]


def _recorded(label: str, *, message: str | None = None) -> httpx2.Response:
    """The response recorded under `label`; `message` rewords a refusal's provider message."""
    response = EXCHANGES[label]["response"]
    body = response["body"]
    if message is not None:
        envelope = json.loads(body)
        raw = json.loads(envelope["error"]["metadata"]["raw"])
        raw["error"]["message"] = message
        envelope["error"]["metadata"]["raw"] = json.dumps(raw)
        body = json.dumps(envelope)
    return httpx2.Response(
        response["status"],
        content=body.encode(),
        headers={"content-type": response["content_type"]},
    )


def _sent(label: str) -> dict[str, object]:
    return EXCHANGES[label]["request"]["body"]


class Replay:
    """OpenRouter answering with recorded responses, in order; keeps what was sent."""

    def __init__(self, *responses: httpx2.Response) -> None:
        self.responses = list(responses)
        self.bodies: list[dict[str, object]] = []
        self.log: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        self.log.append("request")
        return self.responses.pop(0)

    @asynccontextmanager
    async def model(self, model_class: type[OpenRouterModel]) -> AsyncIterator[OpenRouterModel]:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(self)) as client:
            yield model_class(
                MODEL, provider=OpenRouterProvider(api_key="sk-or-test", http_client=client)
            )


def _retry(response: ModelResponse) -> ModelRequest:
    """The output validator's retry for the response's tool call, as record.py sent it."""
    call = next(part for part in response.parts if isinstance(part, ToolCallPart))
    return ModelRequest(
        parts=[
            ToolReturnPart(
                tool_name="answer",
                content="Name the criterion you checked.",
                tool_call_id=call.tool_call_id,
                outcome="retried",
            )
        ]
    )


def _signatures(response: ModelResponse) -> list[str | None]:
    return [part.signature for part in response.parts if isinstance(part, ThinkingPart)]


async def _first_history(model_class: type[OpenRouterModel]) -> list[ModelMessage]:
    """The recorded first answer, parsed by Pydantic AI itself, and the retry after it."""
    first: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart(content=PROMPT)])]
    async with Replay(_recorded("a1_first_answer")).model(model_class) as model:
        answer = await model.request(first, SETTINGS, PARAMS)
    return [*first, answer, _retry(answer)]


@pytest.mark.parametrize("model_class", MODELS)
async def test_the_echo_anthropic_accepted_is_the_one_pydantic_ai_sends(
    model_class: type[OpenRouterModel],
):
    """The installed SDK reproduces the accepted requests, including reasoning order."""
    replay = Replay(
        _recorded("a1_first_answer"),
        _recorded("a2_echo_unchanged"),
        _recorded("a3_second_echo_unchanged"),
    )
    async with replay.model(model_class) as model:
        first: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart(content=PROMPT)])]

        a1 = await model.request(first, SETTINGS, PARAMS)
        history = [*first, a1, _retry(a1)]
        a2 = await model.request(history, SETTINGS, PARAMS)
        a3 = await model.request([*history, a2, _retry(a2)], SETTINGS, PARAMS)

        assert replay.bodies == [
            _sent("a1_first_answer"),
            _sent("a2_echo_unchanged"),
            _sent("a3_second_echo_unchanged"),
        ]
        assert _signatures(a1) == ["SIG_1"]
        assert _signatures(a3) == ["SIG_3", "SIG_4"]


WORDINGS = pytest.mark.parametrize(
    "wording", [None, MODIFIED_REFUSAL], ids=["recorded-signature", "cannot-be-modified"]
)


@WORDINGS
@pytest.mark.parametrize("stream", [False, True], ids=["request", "stream"])
async def test_the_upstream_model_alone_raises_the_refusal_the_adapter_resends(
    wording: str | None, stream: bool
):
    """Unwrapped, a reasoning refusal fails the request after one attempt."""
    label = "b2_signature_changed_stream" if stream else "b1_signature_changed"
    replay = Replay(
        _recorded(label, message=wording), _recorded("b3_resend_without_reasoning_stream")
    )
    async with replay.model(OpenRouterModel) as model:
        history = await _first_history(OpenRouterModel)

        with pytest.raises(ModelRequestRejectedError) as raised:
            if stream:
                async with model.request_stream(history, SETTINGS, PARAMS):
                    pass
            else:
                await model.request(history, SETTINGS, PARAMS)

        assert raised.value.status_code == 400
        assert (wording or "Invalid `signature` in `thinking` block") in str(raised.value.body)
        assert refused_reasoning(raised.value)
        assert len(replay.bodies) == 1


@WORDINGS
async def test_a_refused_stream_is_resent_once_before_its_first_event(wording: str | None):
    """The recorded signature refusal as it came, and #3091's wording in its envelope."""
    replay = Replay(
        _recorded("b2_signature_changed_stream", message=wording),
        _recorded("b3_resend_without_reasoning_stream"),
    )
    async with replay.model(ReasoningResendOpenRouterModel) as model:
        history = await _first_history(ReasoningResendOpenRouterModel)

        async with model.request_stream(history, SETTINGS, PARAMS) as stream:
            async for _ in stream:
                replay.log.append("event")

        assert replay.log[:3] == ["request", "request", "event"]
        assert replay.log.count("request") == 2
        assert replay.bodies[1] == _sent("b3_resend_without_reasoning_stream")
        assert _signatures(stream.get()) == ["SIG_6", "SIG_7"]


@pytest.mark.parametrize("model_class", MODELS)
@pytest.mark.parametrize("stream", [False, True], ids=["request", "stream"])
async def test_another_refusal_is_raised_as_upstream_raises_it(
    model_class: type[OpenRouterModel], stream: bool
):
    """A 400 about anything but the reasoning reaches the run unchanged, after one request."""
    label = "b2_signature_changed_stream" if stream else "b1_signature_changed"
    other = "messages.1.content.0: tool_use ids must be unique"
    replay = Replay(
        _recorded(label, message=other), _recorded("b3_resend_without_reasoning_stream")
    )
    async with replay.model(model_class) as model:
        history = await _first_history(model_class)

        with pytest.raises(ModelRequestRejectedError) as raised:
            if stream:
                async with model.request_stream(history, SETTINGS, PARAMS):
                    pass
            else:
                await model.request(history, SETTINGS, PARAMS)

        assert raised.value.status_code == 400
        assert other in str(raised.value.body)
        assert not refused_reasoning(raised.value)
        assert len(replay.bodies) == 1


async def test_the_resend_keeps_the_history_as_it_arrived():
    replay = Replay(
        _recorded("b2_signature_changed_stream", message=MODIFIED_REFUSAL),
        _recorded("b3_resend_without_reasoning_stream"),
    )
    async with replay.model(ReasoningResendOpenRouterModel) as model:
        history = await _first_history(ReasoningResendOpenRouterModel)
        before = copy.deepcopy(history)

        async with model.request_stream(history, SETTINGS, PARAMS) as stream:
            async for _ in stream:
                pass

        assert history == before
        answer = history[1]
        assert isinstance(answer, ModelResponse)
        assert _signatures(answer) == ["SIG_1"]
        refused_messages = replay.bodies[0]["messages"]
        assert isinstance(refused_messages, list)
        assert "reasoning_details" in refused_messages[1]


@WORDINGS
async def test_the_resent_answer_carries_only_its_own_usage_and_cost(wording: str | None):
    """The refusal carried no usage; what the run is charged is the resent answer's."""
    refusal = json.loads(EXCHANGES["b2_signature_changed_stream"]["response"]["body"])
    replay = Replay(
        _recorded("b2_signature_changed_stream", message=wording),
        _recorded("b3_resend_without_reasoning_stream"),
    )
    async with replay.model(ReasoningResendOpenRouterModel) as adapter:
        model = OpenRouterCostModel(adapter)
        history = await _first_history(ReasoningResendOpenRouterModel)

        async with model.request_stream(history, SETTINGS, PARAMS) as stream:
            async for _ in stream:
                pass

        assert "usage" not in refusal
        answer = stream.get()
        # The refusal carried no usage, so the run is charged for the resent answer alone.
        assert (answer.usage.input_tokens, answer.usage.output_tokens) == (833, 212)
        assert answer.usage.cost == Decimal("0.007572")
        assert getattr(answer.usage, "provider_reported_requests", 0) == 1
        assert len(replay.bodies) == 2
        assert answer.provider_details is not None
        assert Decimal(str(answer.provider_details["cost"])) == Decimal("0.007572")
