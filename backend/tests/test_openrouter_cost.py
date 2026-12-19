"""OpenRouter's reported bill reaches the budget as the request's cost.

Driven through `build_model` and the real `OpenRouterModel` over an
`httpx2.MockTransport`, so the bill comes off the wire the way Pydantic AI reads
it: an upgrade that moves it elsewhere fails here rather than in a run's total.
"""

import json
from decimal import Decimal
from unittest.mock import patch

import httpx2
import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelRequest, UserPromptPart
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.providers.openrouter import OpenRouterProvider
from pydantic_ai.usage import RequestUsage, RunUsage

from app.agents.capabilities.budget import (
    BudgetExceeded,
    BudgetGuard,
    BudgetScope,
    SpendLedger,
    SpendLimit,
)
from app.agents.model_resolver import ResolvedCredential, build_model
from app.agents.openrouter_cost import OpenRouterCostModel, count_reported_bill
from app.agents.openrouter_model import ReasoningResendOpenRouterModel
from app.core.secret_kinds import ApiKeySecret
from app.schemas.token_pricing import TokenPricing

pytestmark = [pytest.mark.anyio, pytest.mark.security]

MODEL = "anthropic/claude-opus-5.5"
UNKNOWN = "acme/never-priced-1"
TOKENS = {"prompt_tokens": 833, "completion_tokens": 212, "total_tokens": 1045}
SNAPSHOT_PRICE = Decimal("0.007572")
REFUSAL = (
    "messages.1.content.0: Invalid `signature` in `thinking` block. "
    "The block is bound to a different conversation."
)


def _answer(usage: dict[str, object], model: str = MODEL) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "gen-1",
            "object": "chat.completion",
            "created": 1,
            "model": model,
            "provider": "Anthropic",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "native_finish_reason": "stop",
                    "message": {"role": "assistant", "content": "hello"},
                }
            ],
            "usage": {**TOKENS, **usage},
        },
    )


def _stream(usage: dict[str, object]) -> httpx2.Response:
    def chunk(delta: dict[str, object], finish: str | None, **extra: object) -> str:
        body = {
            "id": "gen-2",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": MODEL,
            "provider": "Anthropic",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            **extra,
        }
        return f"data: {json.dumps(body)}\n\n"

    text = (
        chunk({"role": "assistant", "content": "hello"}, None)
        + chunk({}, "stop", usage={**TOKENS, **usage})
        + "data: [DONE]\n\n"
    )
    return httpx2.Response(200, text=text, headers={"content-type": "text/event-stream"})


def _refused() -> httpx2.Response:
    raw = json.dumps(
        {"type": "error", "error": {"type": "invalid_request_error", "message": REFUSAL}}
    )
    return httpx2.Response(
        400,
        json={
            "error": {
                "code": 400,
                "message": "Provider returned error",
                "metadata": {"raw": raw, "provider_name": "Anthropic"},
            }
        },
    )


class OpenRouter:
    """A scripted OpenRouter behind `build_model`: answers in order, counts requests."""

    def __init__(self, *answers: httpx2.Response) -> None:
        self.answers = list(answers)
        self.requests = 0

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests += 1
        return self.answers.pop(0)

    def build(self, model: str = MODEL, *, custom_pricing: TokenPricing | None = None) -> Model:
        credential = ResolvedCredential(
            provider="openrouter",
            secret=ApiKeySecret(api_key="sk-or-test"),
            custom_pricing=custom_pricing,
        )
        client = httpx2.AsyncClient(transport=httpx2.MockTransport(self))
        with patch.object(OpenRouterProvider, "_get_http_client", return_value=client):
            built = build_model(credential, model)
        return built


def _messages() -> list[ModelMessage]:
    return [ModelRequest(parts=[UserPromptPart(content="hello")])]


async def test_openrouters_bill_is_booked_instead_of_the_snapshot_price():
    model = OpenRouter(_answer({"cost": 0.5})).build()

    response = await model.request(_messages(), None, ModelRequestParameters())
    entry = SpendLedger().record(MODEL, response.usage, "openrouter")

    assert entry.cost_usd == Decimal("0.5")
    assert entry.provider_reported
    assert entry.priced


async def test_a_streamed_bill_is_booked_from_the_last_chunk():
    model = OpenRouter(_stream({"cost": 0.5})).build()

    async with model.request_stream(_messages(), None, ModelRequestParameters()) as stream:
        async for _ in stream:
            pass
    entry = SpendLedger().record(MODEL, stream.usage, "openrouter")

    assert entry.cost_usd == Decimal("0.5")
    assert entry.provider_reported


async def test_an_answer_without_a_bill_is_priced_from_the_snapshot():
    model = OpenRouter(_answer({})).build()

    response = await model.request(_messages(), None, ModelRequestParameters())
    entry = SpendLedger().record(MODEL, response.usage, "openrouter")

    assert response.usage.cost is None
    assert entry.cost_usd == SNAPSHOT_PRICE
    assert not entry.provider_reported


async def test_a_model_the_snapshot_does_not_know_is_priced_from_its_bill():
    billed = (
        await OpenRouter(_answer({"cost": 0.25}, UNKNOWN))
        .build(UNKNOWN)
        .request(_messages(), None, ModelRequestParameters())
    )
    unbilled = (
        await OpenRouter(_answer({}, UNKNOWN))
        .build(UNKNOWN)
        .request(_messages(), None, ModelRequestParameters())
    )
    priced, unpriced = SpendLedger(), SpendLedger()

    assert priced.record(UNKNOWN, billed.usage, "openrouter").cost_usd == Decimal("0.25")
    assert not priced.has_unpriced_models
    assert not unpriced.record(UNKNOWN, unbilled.usage, "openrouter").priced
    assert unpriced.has_unpriced_models


async def test_a_byok_request_books_openrouters_fee_and_the_upstream_inference():
    usage: dict[str, object] = {
        "cost": 0.0001,
        "is_byok": True,
        "cost_details": {"upstream_inference_cost": 0.0075},
    }
    model = OpenRouter(_answer(usage)).build()

    response = await model.request(_messages(), None, ModelRequestParameters())
    entry = SpendLedger().record(MODEL, response.usage, "openrouter")

    assert entry.cost_usd == Decimal("0.0076")
    assert entry.provider_reported


@pytest.mark.parametrize(
    "cost", [None, Decimal("-0.5"), Decimal("NaN"), Decimal("Infinity")], ids=str
)
def test_an_unusable_bill_is_not_counted_and_the_snapshot_prices_the_tokens(cost: Decimal | None):
    usage = RequestUsage(input_tokens=833, output_tokens=212, cost=cost)

    count_reported_bill(usage)
    entry = SpendLedger().record(MODEL, usage, "openrouter")

    assert not hasattr(usage, "provider_reported_requests")
    assert entry.cost_usd == SNAPSHOT_PRICE
    assert not entry.provider_reported


async def test_a_profiles_custom_price_overrides_openrouters_bill():
    pricing = TokenPricing(input="2", output="8")
    model = OpenRouter(_answer({"cost": 0.5})).build(custom_pricing=pricing)

    response = await model.request(_messages(), None, ModelRequestParameters())
    entry = SpendLedger().record(MODEL, response.usage, "openrouter")

    assert entry.custom_pricing
    assert not entry.provider_reported
    assert entry.cost_usd == Decimal("0.003362")


async def test_the_bill_of_a_resent_request_is_booked_once():
    """The refusal carries no usage; the cost wrapper sees only the answer after the resend."""
    openrouter = OpenRouter(_refused(), _answer({"cost": 0.5}))
    model = openrouter.build()
    ledger = SpendLedger()

    async with Agent(
        model, capabilities=[BudgetGuard(ledger=ledger, provider="openrouter")]
    ) as agent:
        await agent.run("hello")

    assert isinstance(model, OpenRouterCostModel)
    assert isinstance(model.wrapped, ReasoningResendOpenRouterModel)
    assert openrouter.requests == 2
    assert [(entry.cost_usd, entry.provider_reported) for entry in ledger.entries] == [
        (Decimal("0.5"), True)
    ]


async def test_a_bill_over_the_ceiling_refuses_the_next_request():
    openrouter = OpenRouter(_answer({"cost": 0.5}), _answer({"cost": 0.5}))
    ledger = SpendLedger()
    guard = BudgetGuard(
        ledger=ledger,
        provider="openrouter",
        limits=[SpendLimit(BudgetScope.AGENT, Decimal("0.4"))],
    )

    async with Agent(openrouter.build(), capabilities=[guard]) as agent:
        await agent.run("hello")
        with pytest.raises(BudgetExceeded):
            await agent.run("again")

    assert ledger.total_usd == Decimal("0.5")
    assert openrouter.requests == 1


def test_a_total_with_an_unbilled_request_is_partial():
    billed = RequestUsage(input_tokens=833, output_tokens=212, cost=Decimal("0.5"))
    count_reported_bill(billed)
    total = RunUsage()
    total.incr(billed)
    total.incr(RequestUsage(input_tokens=833, output_tokens=212))
    total.requests = 2

    entry = SpendLedger().record(MODEL, total, "openrouter")

    assert not entry.priced


def test_only_openrouter_is_counted_as_reported():
    openrouter = OpenRouter().build()
    other = build_model(
        ResolvedCredential(provider="groq", secret=ApiKeySecret(api_key="gsk-test")),
        "llama-3.3-70b-versatile",
    )

    assert isinstance(openrouter, OpenRouterCostModel)
    assert isinstance(openrouter.wrapped, ReasoningResendOpenRouterModel)
    assert not isinstance(other, OpenRouterCostModel)
