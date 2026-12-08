"""What a Stav profile's requests carry on the wire: its key, endpoint, region and bill.

Each test reads the request where Stav reads it, through a mock transport behind
the model `build_model` returns, for Chat Completions and Responses, streamed and
not. The region is a data residency control: the provider sends it as a client
default header, and a request's own `extra_headers` (a profile's `params`) would
replace it. The key and endpoint are the profile's, never the deployment
environment's `STAV_API_KEY` or `STAV_BASE_URL`, which the upstream provider
falls back to when it is not handed one.
"""

import inspect
from collections.abc import Mapping
from decimal import Decimal
from typing import Literal
from unittest.mock import patch

import httpx2
import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, UserPromptPart
from pydantic_ai.models import Model, ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.test import TestModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage

from app.agents.model_resolver import (
    ModelRegion,
    ResolvedCredential,
    _StavProvider,
    _StavRegionModel,
    build_model,
)
from app.core.secret_kinds import ApiKeySecret
from tests.test_stav_cost import MODEL, _wire

pytestmark = [pytest.mark.anyio, pytest.mark.security]

HEADER = "X-Stav-Runs-In"
KEY = "sk_stav_test"
BILL = {"cost": "0.01", "cost_currency": "USD"}

API = pytest.mark.parametrize("api", ["chat", "responses"])
STREAM = pytest.mark.parametrize("stream", [False, True])


@pytest.fixture
def received() -> list[httpx2.Request]:
    """Every request the mock Stav transport answered, in order."""
    return []


@pytest.fixture
def stav_wire(received: list[httpx2.Request]):
    """Build a Stav model whose requests reach a mock transport recording into `received`.

    Answers the API and mode the test asks for, so the streamed and the
    non-streamed path are each served the body their parser expects.
    """

    async def build(
        api: Literal["chat", "responses"],
        stream: bool,
        region: ModelRegion | None,
        *,
        base_url: str | None = None,
        bill: Mapping[str, object] = BILL,
        exchange_rates: Mapping[str, Decimal] | None = None,
    ) -> tuple[Model, httpx2.AsyncClient]:
        def respond(request: httpx2.Request) -> httpx2.Response:
            received.append(request)
            return _wire(api, stream, dict(bill))

        transport = httpx2.AsyncClient(transport=httpx2.MockTransport(respond))
        credential = ResolvedCredential(
            provider="stav",
            secret=ApiKeySecret(api_key=KEY),
            base_url=base_url,
            api=api,
            region=region,
            **({"exchange_rates": exchange_rates} if exchange_rates is not None else {}),
        )
        with patch.object(_StavProvider, "_get_http_client", return_value=transport):
            return build_model(credential, MODEL), transport

    return build


async def _run(model: Model, stream: bool, extra_headers: dict[str, str]) -> ModelResponse:
    agent = Agent(model, model_settings={"extra_headers": extra_headers})
    if stream:
        async with agent.run_stream("hello") as result:
            await result.get_output()
        response = result.all_messages()[-1]
        assert isinstance(response, ModelResponse)
        return response
    return (await agent.run("hello")).response


@API
@STREAM
@pytest.mark.parametrize(
    ("base_url", "endpoint"),
    [
        (None, "https://api.stav.ai/v1/"),
        ("https://stav.internal.example/v1", "https://stav.internal.example/v1/"),
    ],
)
async def test_requests_carry_the_tenants_key_to_the_profiles_endpoint(
    monkeypatch: pytest.MonkeyPatch,
    stav_wire,
    received: list[httpx2.Request],
    api: Literal["chat", "responses"],
    stream: bool,
    base_url: str | None,
    endpoint: str,
) -> None:
    """The deployment's environment names neither the key nor the endpoint of a tenant's run."""
    monkeypatch.setenv("STAV_API_KEY", "sk_from_the_environment")
    monkeypatch.setenv("STAV_BASE_URL", "https://environment.example/v1")
    model, transport = await stav_wire(api, stream, "eu", base_url=base_url)
    async with transport:
        await _run(model, stream, {})
    [request] = received
    assert request.headers["authorization"] == f"Bearer {KEY}"
    path = "chat/completions" if api == "chat" else "responses"
    assert str(request.url) == f"{endpoint}{path}"


@API
@STREAM
@pytest.mark.parametrize("header", [HEADER, HEADER.lower()])
@pytest.mark.parametrize(("region", "sent"), [("eu", "eu"), ("eea", "eea"), (None, "eu")])
async def test_a_profiles_headers_cannot_widen_its_region(
    stav_wire,
    received: list[httpx2.Request],
    api: Literal["chat", "responses"],
    stream: bool,
    header: str,
    region: ModelRegion | None,
    sent: str,
) -> None:
    model, transport = await stav_wire(api, stream, region)
    async with transport:
        await _run(model, stream, {header: "us", "x-trace": "kept"})
    [request] = received
    assert request.headers.get_list(HEADER) == [sent]
    assert request.headers["x-trace"] == "kept"


@API
@STREAM
async def test_global_sends_no_region_and_leaves_a_profiles_narrowing_in_place(
    stav_wire, received: list[httpx2.Request], api: Literal["chat", "responses"], stream: bool
) -> None:
    model, transport = await stav_wire(api, stream, "global")
    async with transport:
        await _run(model, stream, {})
        await _run(model, stream, {HEADER: "no"})
    unset, narrowed = received
    assert HEADER not in unset.headers
    assert narrowed.headers[HEADER] == "no"


@API
@STREAM
@pytest.mark.parametrize(
    ("bill", "provenance"),
    [
        (
            BILL,
            {"currency": "USD", "amount": "0.01", "cost_usd": "0.01", "units_per_usd": "1"},
        ),
        (
            {"cost": "0.009", "cost_currency": "EUR"},
            {"currency": "EUR", "amount": "0.009", "cost_usd": "0.01", "units_per_usd": "0.9"},
        ),
    ],
)
async def test_the_billed_amount_currency_and_provenance_reach_the_usage(
    stav_wire,
    api: Literal["chat", "responses"],
    stream: bool,
    bill: Mapping[str, object],
    provenance: dict[str, str],
) -> None:
    """Stav's own bill, converted with the tenant's rate, is what a budget is charged."""
    rates = {"USD": Decimal(1), "EUR": Decimal("0.9")}
    model, transport = await stav_wire(api, stream, "eu", bill=bill, exchange_rates=rates)
    async with transport:
        response = await _run(model, stream, {})
    assert response.usage.provider_reported_cost == {
        "provider": "stav",
        "nok_per_usd": None,
        **provenance,
    }
    assert response.usage.cost == Decimal("0.01")
    assert response.provider_details is not None
    assert {key: response.provider_details[key] for key in bill} == bill


@API
@STREAM
async def test_pydantic_ais_own_stav_models_do_not_report_the_bill_yet(
    received: list[httpx2.Request], api: Literal["chat", "responses"], stream: bool
) -> None:
    """When this fails, Pydantic AI reports Stav's bill itself.

    `StavChatModel` and `StavResponsesModel` then have nothing left to add:
    build Stav's models as Pydantic AI does, and read its keys in `StavCostModel`
    if they differ from `cost` and `cost_currency`.
    """
    from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
    from pydantic_ai.providers.stav import StavProvider

    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda _: _wire(api, stream, dict(BILL)))
    ) as transport:
        provider = StavProvider(api_key=KEY, http_client=transport)
        model_class = OpenAIChatModel if api == "chat" else OpenAIResponsesModel
        response = await _run(model_class(MODEL, provider=provider), stream, {})
    assert "cost" not in (response.provider_details or {})
    assert getattr(response.usage, "provider_reported_cost", None) is None


class _Recorder(TestModel):
    """Records the settings each call reaches the provider's model with."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[ModelSettings | None] = []

    async def count_tokens(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> RequestUsage:
        self.seen.append(model_settings)
        return RequestUsage(input_tokens=1)

    async def compact_messages(
        self, request_context: ModelRequestContext, *, instructions: str | None = None
    ) -> ModelResponse:
        self.seen.append(request_context.model_settings)
        return ModelResponse(parts=[])


async def test_counting_and_compaction_carry_the_region_too() -> None:
    recorder = _Recorder()
    model = _StavRegionModel(recorder, "eea")
    messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("hello")])]
    settings: ModelSettings = {"extra_headers": {HEADER.lower(): "us"}, "temperature": 0.5}

    await model.count_tokens(messages, settings, ModelRequestParameters())
    context = ModelRequestContext(
        model=recorder,
        messages=messages,
        model_settings=settings,
        model_request_parameters=ModelRequestParameters(),
    )
    await model.compact_messages(context)

    assert recorder.seen == [
        {"extra_headers": {HEADER: "eea"}, "temperature": 0.5},
        {"extra_headers": {HEADER: "eea"}, "temperature": 0.5},
    ]
    assert settings == {"extra_headers": {HEADER.lower(): "us"}, "temperature": 0.5}


def test_every_model_call_that_sends_settings_is_covered() -> None:
    """A wrapper only sees the calls it overrides; a new one upstream would bypass the region.

    This fails when Pydantic AI adds a call that takes settings to `Model`, so the
    wrapper is extended rather than silently stepped around.
    """

    def sends_settings(name: str) -> bool:
        function = inspect.unwrap(getattr(Model, name))
        if not (inspect.iscoroutinefunction(function) or inspect.isasyncgenfunction(function)):
            return False
        parameters = inspect.signature(function).parameters
        return "model_settings" in parameters or "request_context" in parameters

    calls = {name for name in dir(Model) if sends_settings(name)}
    assert calls == {"request", "request_stream", "count_tokens", "compact_messages"}
    assert all(name in vars(_StavRegionModel) for name in calls)
