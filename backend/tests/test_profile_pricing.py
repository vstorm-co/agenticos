"""Negotiated rates follow actual profiles through SDK request accounting."""

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager, nullcontext
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError
from pydantic_ai import Agent, RunContext
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models import ModelRequestParameters, StreamedResponse
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage, RunUsage

from app.agents.capabilities._metered import MeteredModel
from app.agents.capabilities.budget import (
    BudgetExceeded,
    BudgetGuard,
    BudgetScope,
    SpendLedger,
    SpendLimit,
    booked_to,
    guarded_by,
    metered_by,
    price_request,
    usage_counts,
    usage_delta,
)
from app.agents.model_resolver import ResolvedCredential, build_model
from app.agents.profile_pricing import ProfilePricingModel, catalog_token_pricing
from app.agents.stream_usage import final_stream_usage
from app.core.exceptions import BadRequestError
from app.core.secret_kinds import ApiKeySecret, NoSecret
from app.schemas.model_profile import ModelProfileCreate, ModelProfileUpdate
from app.schemas.token_pricing import TokenPricing

pytestmark = [pytest.mark.anyio, pytest.mark.security]
RATES = TokenPricing(
    input=Decimal("2"), output=Decimal("8"), cache_read=Decimal("0.5"), cache_write=Decimal("3")
)


def answer(messages, info):
    return ModelResponse(
        parts=[TextPart("done")],
        model_name="same-alias",
        usage=RequestUsage(
            input_tokens=1_000_000,
            output_tokens=500_000,
            cache_read_tokens=200_000,
            cache_write_tokens=100_000,
        ),
    )


def priced(rates=RATES, profile_id=None):
    return ProfilePricingModel(FunctionModel(answer, model_name="same-alias"), rates, profile_id)


@pytest.mark.parametrize(
    "changes,expected",
    [
        ({}, "5.8"),
        ({"cache_read": None, "cache_write": None}, "6"),
        ({"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}, "0"),
    ],
)
def test_cache_tokens_are_not_charged_twice_and_zero_is_a_price(changes, expected):
    rates = TokenPricing.model_validate({**RATES.model_dump(), **changes})
    assert rates.cost(answer([], None).usage) == Decimal(expected)


@pytest.mark.parametrize("field", ["input", "output", "cache_read", "cache_write"])
@pytest.mark.parametrize("value", ["-1", "NaN", "Infinity", "1000001"])
def test_invalid_rates_are_refused(field, value):
    with pytest.raises(ValidationError):
        TokenPricing.model_validate({**RATES.model_dump(), field: value})


def test_creation_requires_both_base_prices_and_updates_distinguish_omission_from_null():
    with pytest.raises(ValidationError):
        ModelProfileCreate(label="x", provider="ollama", model="alias", custom_pricing={"input": 0})
    assert "custom_pricing" not in ModelProfileUpdate().model_fields_set
    assert ModelProfileUpdate(custom_pricing=None).model_fields_set == {"custom_pricing"}
    assert ModelProfileCreate(label="x", provider="ollama", model="alias").custom_pricing is None


@pytest.mark.parametrize(
    "usage",
    [
        RequestUsage(input_tokens=-1),
        RequestUsage(output_tokens=-1),
        RequestUsage(input_tokens=1, cache_read_tokens=2),
        RequestUsage(cache_write_tokens=-1),
    ],
)
def test_inconsistent_usage_never_falls_back_to_an_unrelated_catalog_price(usage):
    priced().apply(usage)
    entry = SpendLedger().record("gpt-4.1", usage, "openai")
    assert not entry.priced
    assert entry.cost_usd == 0


async def test_keyless_profiles_get_their_own_rates_even_for_equal_model_ids():
    ledger = SpendLedger()
    for profile_id, rates in [(uuid4(), RATES), (uuid4(), TokenPricing(input=0, output=0))]:
        response = await priced(rates, profile_id).request([], None, ModelRequestParameters())
        ledger.record(response.model_name, response.usage, "ollama")
        assert response.usage.__dict__["profile_pricing"]["profile_id"] == str(profile_id)
    assert [entry.cost_usd for entry in ledger.entries] == [Decimal("5.8"), 0]
    assert not ledger.has_unpriced_models
    assert not any(entry.provider_reported for entry in ledger.entries)


async def test_fallback_uses_the_responding_profiles_price_and_delegate_attribution():
    def fail(messages, info):
        raise ModelHTTPError(429, "same-alias")

    model = FallbackModel(
        ProfilePricingModel(FunctionModel(fail), TokenPricing(input=100, output=100), uuid4()),
        priced(),
    )
    ledger = SpendLedger()
    guard = BudgetGuard(ledger=ledger, provider="openai")
    with booked_to("child", has_own_row=True):
        await Agent(model, capabilities=[guard.for_delegate(provider="ollama")]).run("hi")
    assert ledger.total_usd == Decimal("5.8")
    assert ledger.share_of("child").cost_usd == ledger.total_usd


async def test_custom_cost_is_the_amount_that_exhausts_the_budget():
    ledger = SpendLedger()
    guard = BudgetGuard(
        ledger=ledger,
        provider="ollama",
        limits=[SpendLimit(scope=BudgetScope.ORGANIZATION, limit_usd=Decimal("5"))],
    )
    agent = Agent(priced(), capabilities=[guard])
    await agent.run("hi")
    with pytest.raises(BudgetExceeded):
        await agent.run("again")
    assert len(ledger.entries) == 1


@pytest.mark.parametrize("rates", [RATES, TokenPricing(input=0, output=0)])
async def test_omitted_usage_is_partial_and_refuses_the_next_capped_request(
    rates: TokenPricing,
) -> None:
    def missing_usage(messages: list[ModelMessage], info: object) -> ModelResponse:
        return ModelResponse(parts=[TextPart("answer")], usage=RequestUsage(unmeasured_requests=1))

    ledger = SpendLedger()
    guard = BudgetGuard(ledger=ledger, limits=[SpendLimit(BudgetScope.RUN, Decimal("1"))])
    model = ProfilePricingModel(FunctionModel(missing_usage), rates, None)
    async with Agent(model, capabilities=[guard]) as agent:
        await agent.run("hi")
        assert ledger.has_unpriced_models
        assert ledger.entries[0].custom_pricing
        assert not await guard.can_afford_next_request()
        with pytest.raises(BadRequestError, match="incomplete"):
            await agent.run("again")
    assert len(ledger.entries) == 1


def test_partly_unmeasured_custom_usage_retains_its_known_subtotal() -> None:
    usage = RequestUsage(input_tokens=1_000_000, unmeasured_requests=1)
    priced().apply(usage)
    ledger = SpendLedger()
    entry = ledger.record("alias", usage, "ollama")
    assert entry.cost_usd == Decimal("2")
    assert entry.custom_pricing and not entry.priced


@pytest.mark.parametrize("input_tokens, expected", [(0, "0"), (1_000_000, "2")])
async def test_nested_unmeasured_custom_usage_keeps_its_subtotal_and_budget_refusal(
    input_tokens: int,
    expected: str,
) -> None:
    total = RunUsage()
    before = usage_counts(total)
    request = RequestUsage(input_tokens=input_tokens, unmeasured_requests=1)
    priced().apply(request)
    total.incr(request)
    total.requests += 1
    delta = usage_delta(before, total)
    assert delta is not None and delta.unmeasured_requests == 1
    ledger = SpendLedger()
    entry = ledger.record("alias", delta, "ollama")
    assert entry.cost_usd == Decimal(expected)
    assert entry.custom_pricing and not entry.priced
    guard = BudgetGuard(ledger=ledger, limits=[SpendLimit(BudgetScope.RUN, Decimal("10"))])
    assert not await guard.can_afford_next_request()
    with pytest.raises(BadRequestError, match="incomplete"):
        await guard.assert_within_budget()


async def test_streamed_usage_is_priced_before_it_reaches_the_guard():
    async def stream(messages, info):
        yield "hello world"

    model = ProfilePricingModel(
        FunctionModel(stream_function=stream, model_name="unknown"), RATES, uuid4()
    )
    ledger = SpendLedger()
    async with Agent(model, capabilities=[BudgetGuard(ledger=ledger)]).run_stream("hi") as result:
        await result.get_output()
    assert ledger.total_usd > 0
    assert not ledger.has_unpriced_models


async def test_stream_failure_before_admission_does_not_invent_priced_usage(monkeypatch):
    from unittest.mock import MagicMock

    opening = MagicMock()
    opening.__aenter__.side_effect = RuntimeError("provider offline")
    wrapped = FunctionModel(answer)
    monkeypatch.setattr(wrapped, "request_stream", lambda *args: opening)
    ledger = SpendLedger()
    model = ProfilePricingModel(wrapped, RATES, None)
    with pytest.raises(RuntimeError, match="provider offline"):
        async with Agent(model, capabilities=[BudgetGuard(ledger=ledger)]).run_stream("hi"):
            pass
    assert ledger.entries == []


@pytest.mark.parametrize("rates", [RATES, TokenPricing(input=0, output=0)])
def test_aggregate_and_nested_deltas_preserve_profile_costs_including_free_requests(rates):
    total = RunUsage()
    before = usage_counts(total)
    request = answer([], None).usage
    priced(rates).apply(request)
    total.incr(request)
    total.requests += 1
    delta = usage_delta(before, total)
    assert delta is not None
    ledger = SpendLedger()
    entry = ledger.record("unknown", delta, "ollama")
    assert entry.cost_usd == rates.cost(request)
    assert entry.priced
    total.incr(RequestUsage(input_tokens=30))
    total.requests += 1
    assert not ledger.record("unknown", total, "ollama").priced


def test_provider_bill_is_overridden_but_preserved_as_request_provenance():
    usage = answer([], None).usage
    usage.cost = Decimal(99)
    usage.provider_reported_cost_usd = Decimal(99)
    usage.provider_reported_requests = 1
    priced().apply(usage)
    assert price_request(usage, "known", "stav") == Decimal("5.8")
    assert not SpendLedger().record("known", usage, "stav").provider_reported


def test_catalog_rates_and_estimates_do_not_depend_on_a_saved_override():
    auto = catalog_token_pricing("openai", "gpt-4.1")
    assert auto is not None and auto.input > 0
    assert catalog_token_pricing("ollama", "unknown") is None
    assert catalog_token_pricing("github_copilot", "gpt-4.1") is None
    assert (
        price_request(
            RequestUsage(input_tokens=1_000_000), "gpt-4.1", "openai", custom_pricing=RATES
        )
        == 2
    )


def test_client_construction_keeps_pricing_on_keyless_profiles(monkeypatch):
    monkeypatch.setattr(
        "app.agents.model_resolver._build_model", lambda *args: FunctionModel(answer)
    )
    credential = ResolvedCredential(
        provider="ollama", secret=NoSecret(), custom_pricing=RATES, profile_id=uuid4()
    )
    assert isinstance(build_model(credential, "same-alias"), ProfilePricingModel)


def test_case_generation_estimate_uses_custom_rates_for_an_unknown_alias():
    from app.services.case_generation.estimate import estimate_cost

    assert estimate_cost(
        "abcd",
        1,
        model_name="unknown",
        provider="ollama",
        custom_pricing=TokenPricing(input="2", output="5"),
    ) == Decimal("0.005002")


async def test_incomplete_custom_usage_refuses_further_spending_under_a_budget():
    from app.core.exceptions import BadRequestError

    usage = RequestUsage(input_tokens=1, cache_read_tokens=2)
    priced().apply(usage)
    ledger = SpendLedger()
    ledger.record("alias", usage, "ollama")
    guard = BudgetGuard(
        ledger=ledger, limits=[SpendLimit(scope=BudgetScope.RUN, limit_usd=Decimal("1"))]
    )
    with pytest.raises(BadRequestError, match="incomplete"):
        await guard.assert_within_budget()
    assert not await guard.can_afford_next_request()
    guard.limits = []
    await guard.assert_within_budget()
    assert await guard.can_afford_next_request()


def test_invalid_custom_usage_survives_aggregate_and_nested_accounting():
    total = RunUsage()
    before = usage_counts(total)
    request = RequestUsage(input_tokens=1, cache_read_tokens=2)
    priced().apply(request)
    total.incr(request)
    total.requests += 1
    delta = usage_delta(before, total)
    assert delta is not None
    entry = SpendLedger().record("gpt-4.1", delta, "openai")
    assert not entry.priced and entry.custom_pricing


@pytest.mark.parametrize("cost", [None, Decimal("-1"), Decimal("NaN"), Decimal("Infinity")])
def test_invalid_tagged_costs_cannot_reduce_spending_or_become_a_catalog_price(cost):
    usage = RequestUsage(input_tokens=10, cost=cost, profile_priced_requests=1)
    entry = SpendLedger().record("gpt-4.1", usage, "openai")
    assert entry.cost_usd == 0 and not entry.priced


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("capped", [False, True])
@pytest.mark.parametrize(
    ("provider", "model_name"),
    [
        ("martllm", "gpt-4o"),
        ("requesty", "openai/gpt-4o"),
        ("requesty", "openai/gpt-4o@eu"),
        ("atlara", "gpt-4o"),
        ("atlara", "DeepSeek-V4.1-Flash"),
        ("straitly", "claude-sonnet-5-5"),
        ("straitly", "deepseek/deepseek-v4-1-flash-1017"),
        ("bf16", "deepseek/deepseek-v4-flash"),
        ("bf16", "deepseek/deepseek-v4.1-flash-uncensored"),
        ("cheaper_inference", "gpt-5.4-mini"),
        ("worldrouter", "deepseek-v4-flash"),
        ("hopscotch", "z-ai/glm-5.3"),
        ("xindu", "gpt-6.3-astra"),
        ("hopscotch", "anthropic/claude-sonnet-5-5"),
        ("voight", "qwen/qwen3.8-27b"),
        ("voight", "z-ai/glm-5.4"),
        ("nodecode", "nodecode-cyber-v1"),
        ("trustedrouter", "anthropic/claude-sonnet-5.5"),
        ("aiapi_network", "deepseek-v4.1-flash"),
        ("quicksilverpro", "deepseek-v4.1-flash-1214"),
    ],
)
async def test_gateway_price_cannot_borrow_the_vendor_snapshot(
    monkeypatch: pytest.MonkeyPatch, streaming: bool, capped: bool, provider: str, model_name: str
) -> None:
    from pydantic_ai.models.test import TestModel

    from app.agents.capabilities.budget import guarded_by
    from app.core.secret_kinds import ApiKeySecret

    inner = TestModel(model_name=model_name)
    monkeypatch.setattr("app.agents.model_resolver._build_model", lambda *args: inner)
    credential = ResolvedCredential(provider=provider, secret=ApiKeySecret(api_key="test-only"))
    model = build_model(credential, model_name)
    limits = [SpendLimit(BudgetScope.RUN, Decimal("1"))] if capped else []
    guard = BudgetGuard(provider=provider, limits=limits)

    async def request() -> None:
        with guarded_by(guard):
            agent = Agent(model, capabilities=[guard])
            if streaming:
                async with agent.run_stream("hello") as result:
                    await result.get_output()
            else:
                await agent.run("hello")

    if capped:
        with pytest.raises(BadRequestError, match="active dollar budget"):
            await request()
        assert inner.last_model_request_parameters is None
        assert guard.ledger.entries == []
    else:
        await request()
        assert inner.last_model_request_parameters is not None
        assert guard.ledger.has_unpriced_models


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize(
    ("provider", "model_name"),
    [
        ("martllm", "gpt-4o"),
        ("requesty", "openai/gpt-4o@eu"),
        ("atlara", "DeepSeek-V4.1-Flash"),
        ("straitly", "claude-sonnet-5-5"),
        ("bf16", "deepseek/deepseek-v4.1-flash-uncensored"),
        ("cheaper_inference", "gpt-5.4-mini"),
        ("worldrouter", "deepseek-v4-flash"),
        ("hopscotch", "z-ai/glm-5.3"),
        ("voight", "qwen/qwen3.8-27b"),
        ("nodecode", "nodecode-cyber-v1"),
        ("trustedrouter", "anthropic/claude-sonnet-5.5"),
        ("xindu", "gpt-6.3-astra"),
        ("aiapi_network", "deepseek-v4.1-flash"),
        ("quicksilverpro", "deepseek-v4.1-flash-1214"),
    ],
)
async def test_gateway_explicit_profile_rates_support_a_capped_run(
    monkeypatch: pytest.MonkeyPatch, streaming: bool, provider: str, model_name: str
) -> None:
    from pydantic_ai.models.test import TestModel

    from app.agents.capabilities.budget import guarded_by
    from app.core.secret_kinds import ApiKeySecret

    monkeypatch.setattr(
        "app.agents.model_resolver._build_model", lambda *args: TestModel(model_name=model_name)
    )
    rates = TokenPricing(input=1, output=2)
    credential = ResolvedCredential(
        provider=provider,
        secret=ApiKeySecret(api_key="test-only"),
        custom_pricing=rates,
    )
    model = build_model(credential, model_name)
    guard = BudgetGuard(provider=provider, limits=[SpendLimit(BudgetScope.RUN, Decimal("1"))])
    with guarded_by(guard):
        agent = Agent(model, capabilities=[guard])
        if streaming:
            async with agent.run_stream("hello") as result:
                await result.get_output()
        else:
            await agent.run("hello")
    assert guard.ledger.total_usd > 0
    assert not guard.ledger.has_unpriced_models


class _EstimatedUsageModel(TestModel):
    verified_bill: bool = False

    def _fill_cost(self, usage: RequestUsage) -> None:
        usage.cost = Decimal("7")
        if self.verified_bill:
            setattr(usage, "provider_reported_cost_usd", Decimal("7"))  # noqa: B010 - SDK usage provenance
            setattr(usage, "provider_reported_requests", 1)  # noqa: B010 - SDK usage counter

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        response = await super().request(messages, model_settings, model_request_parameters)
        self._fill_cost(response.usage)
        return response

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[object] | None = None,
    ) -> AsyncGenerator[StreamedResponse]:
        async with super().request_stream(
            messages, model_settings, model_request_parameters, run_context
        ) as stream:
            yield stream
        # An SDK estimate may arrive only when the provider's stream closes.
        self._fill_cost(final_stream_usage(stream))


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("ambient", [False, True])
@pytest.mark.parametrize("custom_rates", [False, True])
async def test_a_martllm_fallback_never_inherits_its_openai_primary_snapshot_price(
    monkeypatch: pytest.MonkeyPatch, streaming: bool, ambient: bool, custom_rates: bool
) -> None:
    def unavailable(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise ModelHTTPError(status_code=503, model_name="gpt-4o")

    async def unavailable_stream(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str]:
        # A provider may refuse before producing its first stream event.
        yield str(unavailable(messages, info))

    inner = _EstimatedUsageModel(custom_output_text="fallback answer", model_name="gpt-4o")
    monkeypatch.setattr("app.agents.model_resolver._build_model", lambda *args: inner)
    credential = ResolvedCredential(
        provider="martllm",
        secret=ApiKeySecret(api_key="synthetic-only"),
        custom_pricing=RATES if custom_rates else None,
    )
    routed = FallbackModel(
        FunctionModel(unavailable, stream_function=unavailable_stream, model_name="gpt-4o"),
        build_model(credential, "gpt-4o"),
    )
    ledger = SpendLedger()
    guard = BudgetGuard(provider="openai", ledger=ledger)
    agent = Agent(
        MeteredModel(routed) if ambient else routed,
        capabilities=[] if ambient else [guard],
    )
    before = usage_counts(RunUsage())
    with guarded_by(guard), metered_by(ledger) if ambient else nullcontext():
        if streaming:
            async with agent.run_stream("hello") as streamed:
                assert await streamed.get_output() == "fallback answer"
            usage = streamed.usage
        else:
            result = await agent.run("hello")
            assert result.output == "fallback answer"
            usage = result.usage
    assert ledger.has_unpriced_models is not custom_rates
    assert len(ledger.entries) == 1
    delta = usage_delta(before, usage)
    assert delta is not None
    assert SpendLedger().record("gpt-4o", delta, "openai").priced is custom_rates
    if custom_rates:
        assert usage.cost is not None and usage.cost > 0
        assert usage.cost != Decimal("7")
    else:
        assert usage.cost is None
        assert usage.__dict__["provider_unpriced_requests"] == 1
        assert ledger.total_usd == 0


@pytest.mark.parametrize("streaming", [False, True])
async def test_a_verified_bill_on_martllm_usage_is_preserved(
    monkeypatch: pytest.MonkeyPatch, streaming: bool
) -> None:
    inner = _EstimatedUsageModel(custom_output_text="billed", model_name="gpt-4o")
    inner.verified_bill = True
    monkeypatch.setattr("app.agents.model_resolver._build_model", lambda *args: inner)
    model = build_model(
        ResolvedCredential(provider="martllm", secret=ApiKeySecret(api_key="synthetic-only")),
        "gpt-4o",
    )
    ledger = SpendLedger()
    agent = Agent(model, capabilities=[BudgetGuard(provider="openai", ledger=ledger)])
    if streaming:
        async with agent.run_stream("hello") as streamed:
            assert await streamed.get_output() == "billed"
        usage = streamed.usage
    else:
        result = await agent.run("hello")
        assert result.output == "billed"
        usage = result.usage
    assert ledger.total_usd == usage.cost == Decimal("7")
    assert not ledger.has_unpriced_models
    assert ledger.entries[0].provider_reported


async def _assert_martllm_reverse_fallback(
    monkeypatch: pytest.MonkeyPatch,
    *,
    provider: str,
    streaming: bool,
    capped: bool,
    ambient: bool,
    custom_fallback: bool = False,
) -> None:
    name = "gpt-4o" if provider == "openai" else "claude-sonnet-4-6"

    def unavailable(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise ModelHTTPError(status_code=503, model_name=name)

    async def unavailable_stream(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[str]:
        yield str(unavailable(messages, info))

    failed = FunctionModel(unavailable, stream_function=unavailable_stream, model_name=name)
    fallback = TestModel(custom_output_text="priced fallback", model_name=name)
    # TestModel stamps both response forms from this pinned SDK test seam.
    fallback._system = provider
    monkeypatch.setattr(
        "app.agents.model_resolver._build_model",
        lambda credential, *args: failed if credential.provider == "martllm" else fallback,
    )
    rates = TokenPricing(input=17, output=23) if custom_fallback else None
    primary = build_model(
        ResolvedCredential(
            provider="martllm",
            secret=ApiKeySecret(api_key="synthetic-primary"),
            custom_pricing=RATES if capped else None,
        ),
        name,
    )
    secondary = build_model(
        ResolvedCredential(
            provider=provider,
            secret=ApiKeySecret(api_key="synthetic-fallback"),
            custom_pricing=rates,
        ),
        name,
    )
    model = FallbackModel(primary, secondary)
    ledger = SpendLedger()
    guard = BudgetGuard(
        provider="martllm",
        ledger=ledger,
        limits=[SpendLimit(BudgetScope.RUN, Decimal("1"))] if capped else [],
    )
    agent = Agent(
        MeteredModel(model) if ambient else model, capabilities=[] if ambient else [guard]
    )
    expected = Decimal(0)
    with guarded_by(guard), metered_by(ledger) if ambient else nullcontext():
        for _ in range(2):
            if streaming:
                async with agent.run_stream("hello") as streamed:
                    assert await streamed.get_output() == "priced fallback"
                usage, messages = streamed.usage, streamed.all_messages()
            else:
                result = await agent.run("hello")
                assert result.output == "priced fallback"
                usage, messages = result.usage, result.all_messages()
            response = messages[-1]
            assert isinstance(response, ModelResponse) and response.provider_name == provider
            cost = price_request(usage, name, provider, custom_pricing=rates)
            assert cost is not None and cost > 0
            expected += cost
            assert not ledger.has_unpriced_models
    assert len(ledger.entries) == 2
    assert ledger.total_usd == expected
    assert all(entry.priced and entry.custom_pricing is custom_fallback for entry in ledger.entries)


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("capped", [False, True])
@pytest.mark.parametrize("ambient", [False, True])
async def test_martllm_primary_keeps_the_actual_fallback_catalog_price(
    monkeypatch: pytest.MonkeyPatch, provider: str, streaming: bool, capped: bool, ambient: bool
) -> None:
    await _assert_martllm_reverse_fallback(
        monkeypatch, provider=provider, streaming=streaming, capped=capped, ambient=ambient
    )


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("ambient", [False, True])
async def test_martllm_primary_preserves_explicit_fallback_profile_rates(
    monkeypatch: pytest.MonkeyPatch, streaming: bool, ambient: bool
) -> None:
    await _assert_martllm_reverse_fallback(
        monkeypatch,
        provider="openai",
        streaming=streaming,
        capped=True,
        ambient=ambient,
        custom_fallback=True,
    )
