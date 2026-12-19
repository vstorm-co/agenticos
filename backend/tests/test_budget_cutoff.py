"""A model request cut off mid-flight is booked, unpriced (#3571)."""

import asyncio
from collections.abc import AsyncIterator
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

from app.agents.capabilities.budget import BudgetGuard, SpendLedger

pytestmark = pytest.mark.anyio


def _context() -> MagicMock:
    context = MagicMock()
    context.model.model_name = "gpt-4.1"
    return context


@pytest.mark.security
async def test_a_cancelled_request_books_one_unpriced_entry_and_reraises() -> None:
    guard = BudgetGuard(ledger=SpendLedger())

    async def cut_off(_: object) -> ModelResponse:
        await guard.get_wrapper_model(FunctionModel(lambda *_: ModelResponse(parts=[]))).request(
            [], None, ModelRequestParameters()
        )
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await guard.wrap_model_request(MagicMock(), request_context=_context(), handler=cut_off)

    (entry,) = guard.ledger.entries
    assert entry.priced is False
    assert entry.model_name == "gpt-4.1"
    assert entry.cost_usd == Decimal(0)
    assert guard.ledger.has_unpriced_models


async def test_a_provider_error_books_nothing() -> None:
    guard = BudgetGuard(ledger=SpendLedger())
    handler = AsyncMock(side_effect=ModelHTTPError(400, "gpt-4.1", {"error": "bad"}))

    with pytest.raises(ModelHTTPError):
        await guard.wrap_model_request(MagicMock(), request_context=_context(), handler=handler)

    assert guard.ledger.entries == []


async def test_a_normal_request_books_as_before() -> None:
    guard = BudgetGuard(ledger=SpendLedger())
    response = ModelResponse(
        parts=[TextPart("hi")],
        model_name="gpt-4.1",
        usage=RequestUsage(input_tokens=1000, output_tokens=100),
    )
    await guard.wrap_model_request(
        MagicMock(), request_context=_context(), handler=AsyncMock(return_value=response)
    )
    (entry,) = guard.ledger.entries
    assert entry.priced is True
    assert entry.input_tokens == 1000


async def test_a_cancel_before_anything_was_sent_books_nothing() -> None:
    guard = BudgetGuard(ledger=SpendLedger())
    handler = AsyncMock(side_effect=asyncio.CancelledError())

    with pytest.raises(asyncio.CancelledError):
        await guard.wrap_model_request(MagicMock(), request_context=_context(), handler=handler)

    assert guard.ledger.entries == []


async def _cancel_when(guard: BudgetGuard, stream_function: object, reached: asyncio.Event) -> None:
    agent = Agent(FunctionModel(stream_function=stream_function), capabilities=[guard])

    async def run() -> None:
        async with agent.run_stream("hi") as result:
            async for _ in result.stream_text(debounce_by=None):
                pass

    task = asyncio.ensure_future(run())
    await reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.security
async def test_a_stream_cancelled_while_opening_books_one_unpriced_entry() -> None:
    guard = BudgetGuard(ledger=SpendLedger())
    reached = asyncio.Event()

    async def opening(*_: object) -> AsyncIterator[str]:
        reached.set()
        await asyncio.Event().wait()
        yield "never"

    await _cancel_when(guard, opening, reached)

    (entry,) = guard.ledger.entries
    assert entry.priced is False


@pytest.mark.security
async def test_a_stream_cancelled_after_its_first_chunk_books_one_entry() -> None:
    guard = BudgetGuard(ledger=SpendLedger())
    reached = asyncio.Event()

    async def chunks(*_: object) -> AsyncIterator[str]:
        yield "hi"
        reached.set()
        await asyncio.Event().wait()

    await _cancel_when(guard, chunks, reached)

    assert len(guard.ledger.entries) == 1


@pytest.mark.security
async def test_a_stream_that_fails_after_opening_remains_marked_as_sent() -> None:
    guard = BudgetGuard(ledger=SpendLedger())

    async def chunks(*_: object) -> AsyncIterator[str]:
        yield "hi"
        raise ModelHTTPError(502, "gpt-4.1", {})

    model = guard.get_wrapper_model(FunctionModel(stream_function=chunks))
    with pytest.raises(ModelHTTPError):
        async with model.request_stream([], None, ModelRequestParameters()) as response:
            async for _ in response:
                pass

    assert guard.attempt_sent is True


@pytest.mark.security
async def test_a_plain_run_books_one_entry() -> None:
    guard = BudgetGuard(ledger=SpendLedger())
    agent = Agent(
        FunctionModel(lambda *_: ModelResponse(parts=[TextPart("hi")])), capabilities=[guard]
    )

    await agent.run("hi")

    assert len(guard.ledger.entries) == 1


@pytest.mark.security
async def test_a_cancelled_second_attempt_is_not_booked_for_the_first() -> None:
    guard = BudgetGuard(ledger=SpendLedger())

    def refuse(*_: object) -> ModelResponse:
        raise ModelHTTPError(500, "gpt-4.1", {})

    model = guard.get_wrapper_model(FunctionModel(refuse))

    async def handler(_: object) -> ModelResponse:
        with pytest.raises(ModelHTTPError):
            await model.request([], None, ModelRequestParameters())
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await guard.wrap_model_request(MagicMock(), request_context=_context(), handler=handler)

    assert guard.ledger.entries == []
