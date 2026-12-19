"""Count the bill OpenRouter reports as the request's cost.

OpenRouter reports what each request cost in USD, on a whole answer and on the
last chunk of a stream, and Pydantic AI's `OpenRouterModel` puts it in
`usage.cost` - with a BYOK key, OpenRouter's fee plus the upstream provider's
inference cost. The budget trusts a native `usage.cost` only on usage counted as
provider-reported, so `OpenRouterCostModel` counts it before any budget or
ambient meter sees the usage. A request without a valid bill is left alone and
priced from the token snapshot. A profile's custom prices wrap this model and
reset the count, so they stay authoritative.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any

from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import ModelRequestParameters, StreamedResponse
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RequestUsage

from app.agents.stream_usage import final_stream_usage


def count_reported_bill(usage: RequestUsage) -> None:
    """Mark `usage` as provider-reported when it carries a usable USD bill."""
    cost = usage.cost
    if isinstance(cost, Decimal) and cost.is_finite() and cost >= 0:
        setattr(usage, "provider_reported_requests", 1)  # noqa: B010 - SDK's supported extra usage counter


class OpenRouterCostModel(WrapperModel):
    """Count OpenRouter's reported bill before any budget or ambient meter sees it."""

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        response = await self.wrapped.request(messages, model_settings, model_request_parameters)
        count_reported_bill(response.usage)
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
                count_reported_bill(final_stream_usage(stream))
