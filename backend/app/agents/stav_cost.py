"""Translate Stav's billed amount into a request-local USD cost.

Stav reports what a request cost on its usage: `usage.cost` and
`usage.cost_currency`, on a whole answer, the last chunk of a Chat Completions
stream and the `response.completed` event of a Responses stream. Pydantic AI's
OpenAI models map usage to token counts and drop both, so `StavChatModel` and
`StavResponsesModel` keep them in `provider_details`, as `OpenRouterModel` does
for its own cost, through hooks Pydantic AI offers its model subclasses.
`StavCostModel` then converts the bill with the tenant's rate before any budget
or ambient meter sees the usage. No exchange-rate service is called from an
agent request.
"""

import logging
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from openai.types import chat, responses
from pydantic import BaseModel
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters, StreamedResponse
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel, OpenAIStreamedResponse
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RequestUsage

from app.agents.stream_usage import final_stream_usage
from app.core.config import settings

logger = logging.getLogger(__name__)

_BILL_FIELDS = ("cost", "cost_currency")
"""Stav's usage fields, kept under the same keys in `provider_details`."""


def _amount(value: object) -> Decimal | None:
    if not isinstance(value, (str, int, float, Decimal)) or isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and amount >= 0 else None


@dataclass
class _Capture:
    cost: Decimal | None = None
    currency: str | None = None
    exchange_rates: Mapping[str, Decimal] | None = None

    @classmethod
    def from_details(
        cls, details: Mapping[str, Any] | None, exchange_rates: Mapping[str, Decimal] | None
    ) -> _Capture:
        """The bill a response's `provider_details` carry; none unless both fields are valid."""
        amount = _amount((details or {}).get("cost"))
        currency = (details or {}).get("cost_currency")
        if amount is None or not isinstance(currency, str):
            return cls(exchange_rates=exchange_rates)
        return cls(cost=amount, currency=currency, exchange_rates=exchange_rates)

    def apply(self, usage: RequestUsage) -> None:
        if self.cost is None:
            return
        rates = self.exchange_rates or {}
        rate = rates.get(self.currency) if self.currency is not None else None
        if rate is None and self.currency == "NOK":
            rate = settings.STAV_NOK_PER_USD
        if rate is not None and (not rate.is_finite() or rate <= 0):
            rate = None
        if self.currency == "USD" or self.cost.is_zero():
            usd = self.cost
        elif rate is not None:
            usd = self.cost / rate
        else:
            logger.warning(
                "Stav billed cost cannot be converted to USD; configure its currency rate"
            )
            usd = None
        provenance = {
            "provider": "stav",
            "amount": str(self.cost),
            "currency": self.currency,
            "cost_usd": str(usd) if usd is not None else None,
            "nok_per_usd": str(rate) if self.currency == "NOK" and rate is not None else None,
            "units_per_usd": str(rate) if rate is not None else None,
        }
        setattr(usage, "provider_reported_cost", provenance)  # noqa: B010 - SDK serialized provenance
        setattr(usage, "provider_unpriced_requests", int(usd is None))  # noqa: B010 - SDK usage counter
        if usd is None:
            usage.cost = None
            return
        # RequestUsage explicitly supports arbitrary serialized usage fields.
        setattr(usage, "provider_reported_cost_usd", usd)  # noqa: B010 - SDK extension, absent from its static type
        usage.cost = usd
        # Numeric counters survive RequestUsage -> RunUsage aggregation; Decimal extras do not.
        setattr(usage, "provider_reported_requests", 1)  # noqa: B010 - SDK's supported extra usage counter


def _billed(usage: BaseModel | None) -> dict[str, Any]:
    """Stav's bill fields from an SDK usage object, as sent; its types do not declare them."""
    extra = (usage.model_extra if usage is not None else None) or {}
    return {field: extra[field] for field in _BILL_FIELDS if field in extra}


class StavChatModel(OpenAIChatModel):
    """Pydantic AI's Chat Completions model, keeping Stav's bill in `provider_details`."""

    def _process_provider_details(self, response: chat.ChatCompletion) -> dict[str, Any] | None:
        details = super()._process_provider_details(response) or {}
        return {**details, **_billed(response.usage)} or None

    @property
    def _streamed_response_cls(self) -> type[OpenAIStreamedResponse]:
        return _StavChatStream


class _StavChatStream(OpenAIStreamedResponse):
    """Takes the bill from the chunk that carries usage, the last one, without choices."""

    def _map_chunk_provider_details(self, chunk: chat.ChatCompletionChunk) -> dict[str, Any] | None:
        details = super()._map_chunk_provider_details(chunk) or {}
        return {**details, **_billed(chunk.usage)} or None


class StavResponsesModel(OpenAIResponsesModel):
    """Pydantic AI's Responses model, keeping Stav's bill in `provider_details`.

    Pydantic AI calls this hook with a whole response, and for a stream with the
    one its terminal event carries.
    """

    def _process_provider_details(self, response: responses.Response) -> dict[str, Any] | None:
        details = super()._process_provider_details(response) or {}
        return {**details, **_billed(response.usage)} or None


class StavCostModel(WrapperModel):
    """Attach the request's billed cost before any budget or ambient meter sees it."""

    def __init__(self, wrapped: Model, exchange_rates: Mapping[str, Decimal] | None = None) -> None:
        super().__init__(wrapped)
        self.exchange_rates = dict(exchange_rates) if exchange_rates is not None else None

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        response = await self.wrapped.request(messages, model_settings, model_request_parameters)
        _Capture.from_details(response.provider_details, self.exchange_rates).apply(response.usage)
        return response

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,
    ) -> AsyncGenerator[StreamedResponse]:
        async with self.wrapped.request_stream(
            messages, model_settings, model_request_parameters, run_context
        ) as stream:
            try:
                yield stream
            finally:
                bill = _Capture.from_details(stream.provider_details, self.exchange_rates)
                bill.apply(final_stream_usage(stream))
