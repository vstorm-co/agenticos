"""Every judge call goes through here: priced, budgeted, timed and recorded.

The judges are given a `MeteredModel` instead of the model itself. Before each
request it reserves the request's worst case against the run's budget (its
estimated input plus the full `max_tokens` of output, at the model's price) and
refuses the request when that reservation does not fit. After the request it
records the cost of the usage the provider actually reported, at the model's
genai-prices rate.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from time import perf_counter
from typing import Any, Literal

from genai_prices import Usage, calc_price
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters, StreamedResponse
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RequestUsage

CHARS_PER_TOKEN_ESTIMATE = 3
"""Below the usual four, so an input estimate errs high and a reservation covers it."""


class UnpricedModelError(ValueError):
    """The model has no price in the locked genai-prices data, so its spend cannot be capped."""


class BudgetExhaustedError(RuntimeError):
    """A request's worst case does not fit what is left of `--max-usd` or `--max-calls`."""


@dataclass(frozen=True)
class Price:
    """USD per token, from genai-prices."""

    input: Decimal
    output: Decimal

    def cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        return self.input * input_tokens + self.output * output_tokens


def split_model(spec: str) -> tuple[str, str]:
    """`anthropic:claude-haiku-5-5` into its provider and model name."""
    provider, _, name = spec.partition(":")
    if not provider or not name:
        raise ValueError(f"name a model as provider:model, not {spec!r}")
    return provider, name


def price_of(spec: str) -> Price:
    """The model's per-token price, or a refusal when the locked data has none."""
    provider, name = split_model(spec)
    try:
        one = calc_price(
            Usage(input_tokens=1_000_000, output_tokens=1_000_000), name, provider_id=provider
        )
    except LookupError as error:
        raise UnpricedModelError(f"{spec} has no price in the locked genai-prices data") from error
    million = Decimal(1_000_000)
    return Price(
        input=Decimal(one.input_price) / million, output=Decimal(one.output_price) / million
    )


@dataclass(frozen=True)
class Slot:
    """Which arm, case and repeat a judge call is made for."""

    arm: str
    case_id: str
    repeat: int


current_slot: ContextVar[Slot | None] = ContextVar("current_slot", default=None)


@dataclass(frozen=True)
class CallRecord:
    """One judge request as it happened."""

    model: str
    slot: Slot
    outcome: Literal["ok", "timeout", "error", "refused"]
    latency_s: float
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    """From reported usage; 0 when the request failed and none was reported."""
    capped: bool = False
    """The response used every output token allowed, so its answer may be cut off."""
    failure: str = ""
    """For a failed request: the exception's class, and the HTTP status when there was one."""


def describe_failure(error: BaseException) -> str:
    """A failure's class and status, without its message, which may quote the request."""
    status = getattr(error, "status_code", None)
    return type(error).__name__ if status is None else f"{type(error).__name__} {status}"


@dataclass
class Budget:
    """The run's hard caps, and what has been spent against them."""

    max_usd: Decimal
    max_calls: int
    spent: Decimal = Decimal(0)
    calls: int = 0
    exhausted: bool = False

    def reserve(self, worst_case: Decimal) -> None:
        if self.calls >= self.max_calls or self.spent + worst_case > self.max_usd:
            self.exhausted = True
            raise BudgetExhaustedError(
                f"stopping before call {self.calls + 1}: spent {self.spent:.4f} USD of "
                f"{self.max_usd}, the next call could cost up to {worst_case:.4f} USD"
            )
        self.calls += 1

    def charge(self, cost: Decimal) -> None:
        self.spent += cost


@dataclass
class Ledger:
    """Every judge request made in a run."""

    records: list[CallRecord] = field(default_factory=list)


def estimate_input_tokens(messages: list[ModelMessage], parameters: ModelRequestParameters) -> int:
    """A deliberately high estimate of a request's input tokens."""
    sent = len(ModelMessagesTypeAdapter.dump_json(messages))
    tools = sum(len(json.dumps(tool.parameters_json_schema)) for tool in parameters.output_tools)
    return (sent + tools) // CHARS_PER_TOKEN_ESTIMATE + 64


@dataclass(init=False)
class MeteredModel(WrapperModel):
    """A judge model whose every request is budgeted, timed out and recorded."""

    spec: str
    price: Price
    budget: Budget
    ledger: Ledger
    timeout_s: float
    max_tokens: int
    provider_settings: ModelSettings

    def __init__(
        self,
        wrapped: Model,
        *,
        spec: str,
        price: Price,
        budget: Budget,
        ledger: Ledger,
        timeout_s: float,
        max_tokens: int,
        provider_settings: ModelSettings | None = None,
    ) -> None:
        super().__init__(wrapped)
        self.spec = spec
        self.price = price
        self.budget = budget
        self.ledger = ledger
        self.timeout_s = timeout_s
        self.max_tokens = max_tokens
        self.provider_settings = provider_settings or {}

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        slot = current_slot.get()
        if slot is None:
            raise RuntimeError("a judge request was made outside a benchmark slot")
        worst_case = self.price.cost(
            estimate_input_tokens(messages, model_request_parameters), self.max_tokens
        )
        try:
            self.budget.reserve(worst_case)
        except BudgetExhaustedError:
            self.ledger.records.append(
                CallRecord(self.spec, slot, "refused", 0.0, 0, 0, Decimal(0))
            )
            raise
        settings: ModelSettings = {
            **self.provider_settings,
            **(model_settings or {}),
            "max_tokens": self.max_tokens,
        }
        started = perf_counter()
        try:
            async with asyncio.timeout(self.timeout_s):
                response = await self.wrapped.request(messages, settings, model_request_parameters)
        except TimeoutError:
            self._record(slot, "timeout", started, None, worst_case)
            raise
        except Exception as error:
            self._record(slot, "error", started, None, worst_case, describe_failure(error))
            raise
        self._record(slot, "ok", started, response.usage, worst_case)
        return response

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,
    ) -> AsyncIterator[StreamedResponse]:
        """Refused: a streamed request would bypass the budget, and no judge streams."""
        raise NotImplementedError("judges are benchmarked on non-streamed requests")
        yield

    def _record(
        self,
        slot: Slot,
        outcome: Literal["ok", "timeout", "error"],
        started: float,
        usage: RequestUsage | None,
        worst_case: Decimal,
        failure: str = "",
    ) -> None:
        latency = perf_counter() - started
        # Cached input is priced as fresh input, which can only overstate the cost.
        cost = (
            Decimal(0)
            if usage is None
            else self.price.cost(usage.input_tokens, usage.output_tokens)
        )
        # A request that failed may still be billed, and its usage is unknown.
        self.budget.charge(worst_case if usage is None else cost)
        self.ledger.records.append(
            CallRecord(
                self.spec,
                slot,
                outcome,
                latency,
                0 if usage is None else usage.input_tokens,
                0 if usage is None else usage.output_tokens,
                cost,
                capped=usage is not None and usage.output_tokens >= self.max_tokens,
                failure=failure,
            )
        )
