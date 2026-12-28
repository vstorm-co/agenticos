"""Concurrent ambient calls against a budget cap.

Sibling tool calls run at once, and each may make an auxiliary model request -
a tool-call judge asks once per call. Checked without a reservation they all see
the same ledger and each can spend past the cap. Admitted through
`BudgetGuard.ambient_admission` they pass it by at most one request.
"""

import asyncio
import logging
from dataclasses import replace
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import RunContext
from pydantic_ai.usage import RequestUsage, RunUsage

from app.agents.capabilities._ambient import AmbientCallSkipped, run_ambient_agent
from app.agents.capabilities.budget import (
    BudgetGuard,
    BudgetScope,
    SpendEntry,
    SpendLedger,
    SpendLimit,
    ambient_call_admission,
    guarded_by,
    metered_by,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]

REQUEST = Decimal("0.10")


def _entry(
    cost: Decimal = REQUEST, *, priced: bool = True, custom_pricing: bool = False
) -> SpendEntry:
    return SpendEntry(
        model_name="m",
        input_tokens=0,
        output_tokens=0,
        cost_usd=cost,
        priced=priced,
        custom_pricing=custom_pricing,
    )


def _guard(limit: SpendLimit, *booked: SpendEntry) -> BudgetGuard:
    return BudgetGuard(ledger=SpendLedger(entries=list(booked)), limits=[limit])


def _run_cap(limit_usd: Decimal) -> SpendLimit:
    return SpendLimit(scope=BudgetScope.RUN, limit_usd=limit_usd)


class _Calls:
    """Ambient calls that each book `REQUEST` once released, and what happened to them."""

    def __init__(self, guard: BudgetGuard, *, wait_seconds: float = 5.0) -> None:
        self.guard = guard
        self.wait_seconds = wait_seconds
        self.release = asyncio.Event()
        self.ran = 0

    async def call(self, cost_usd: Decimal = Decimal(0)) -> bool:
        async with self.guard.ambient_admission(
            cost_usd, wait_seconds=self.wait_seconds
        ) as admitted:
            if not admitted:
                return False
            self.ran += 1
            await self.release.wait()
            self.guard.ledger.book(_entry())
            return True

    async def start(self, count: int, cost_usd: Decimal = Decimal(0)) -> list[asyncio.Task[bool]]:
        tasks = [asyncio.create_task(self.call(cost_usd)) for _ in range(count)]
        await _settle()
        return tasks


async def _settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


def _spent(guard: BudgetGuard, baseline: Decimal = Decimal(0)) -> Decimal:
    return baseline + guard.ledger.total_usd


async def test_a_fan_out_at_a_run_cap_with_room_for_one_request_makes_one() -> None:
    guard = _guard(_run_cap(Decimal("0.20")), _entry())
    calls = _Calls(guard)

    tasks = await calls.start(5)
    calls.release.set()
    results = await asyncio.gather(*tasks)

    assert results.count(True) == 1
    assert calls.ran == 1
    assert _spent(guard) <= Decimal("0.20")


async def test_a_fan_out_at_an_organization_cap_with_room_for_one_request_makes_one() -> None:
    month = SpendLimit(
        scope=BudgetScope.ORGANIZATION,
        limit_usd=Decimal("10.00"),
        period_spend=AsyncMock(return_value=Decimal("9.80")),
    )
    guard = _guard(month, _entry())
    calls = _Calls(guard)

    tasks = await calls.start(5)
    calls.release.set()
    results = await asyncio.gather(*tasks)

    assert results.count(True) == 1
    assert _spent(guard, Decimal("9.80")) <= Decimal("10.00")


async def test_with_nothing_booked_yet_a_fan_out_runs_one_call_at_a_time() -> None:
    """No request priced yet means no estimate: the first call goes alone and prices the rest."""
    guard = _guard(_run_cap(REQUEST))
    calls = _Calls(guard)

    tasks = await calls.start(5)
    assert calls.ran == 1
    calls.release.set()
    results = await asyncio.gather(*tasks)

    assert results.count(True) == 1
    assert _spent(guard) == REQUEST


async def test_far_from_a_cap_the_calls_still_run_concurrently() -> None:
    guard = _guard(_run_cap(Decimal(100)), _entry())
    calls = _Calls(guard)

    tasks = await calls.start(3)
    assert calls.ran == 3
    calls.release.set()

    assert await asyncio.gather(*tasks) == [True, True, True]


async def test_a_known_price_is_what_each_call_holds() -> None:
    guard = _guard(_run_cap(Decimal("0.25")))
    calls = _Calls(guard)

    tasks = await calls.start(3, REQUEST)
    assert calls.ran == 2
    calls.release.set()
    results = await asyncio.gather(*tasks)

    assert results.count(True) == 2
    assert _spent(guard) <= Decimal("0.25")


async def test_a_cancelled_call_gives_its_place_to_a_waiting_one() -> None:
    guard = _guard(_run_cap(Decimal("0.20")), _entry())
    calls = _Calls(guard)

    first, second = await calls.start(2)
    assert calls.ran == 1
    first.cancel()
    await _settle()
    assert calls.ran == 2
    calls.release.set()

    assert await second is True
    assert (guard.run_state.reserved, guard.run_state.in_flight) == (Decimal(0), 0)


async def test_a_failed_call_gives_its_place_to_a_waiting_one() -> None:
    guard = _guard(_run_cap(Decimal("0.20")), _entry())
    calls = _Calls(guard)
    failing = asyncio.Event()

    async def fails() -> None:
        async with guard.ambient_admission(wait_seconds=5.0) as admitted:
            assert admitted
            await failing.wait()
            raise RuntimeError("the provider timed out")

    first = asyncio.create_task(fails())
    await _settle()
    (second,) = await calls.start(1)
    assert calls.ran == 0
    failing.set()
    with pytest.raises(RuntimeError):
        await first
    await _settle()
    calls.release.set()

    assert await second is True
    assert (guard.run_state.reserved, guard.run_state.in_flight) == (Decimal(0), 0)


async def test_a_call_that_waits_too_long_for_room_is_skipped(
    caplog: pytest.LogCaptureFixture,
) -> None:
    guard = _guard(_run_cap(Decimal("0.20")), _entry())
    holding = _Calls(guard)
    (first,) = await holding.start(1)

    with caplog.at_level(logging.WARNING):
        assert await _Calls(guard, wait_seconds=0.01).call() is False

    assert "was skipped" in caplog.text
    holding.release.set()
    assert await first is True


async def test_a_call_that_may_not_wait_is_refused_at_once() -> None:
    guard = _guard(_run_cap(Decimal("0.20")), _entry())
    holding = _Calls(guard)
    (first,) = await holding.start(1)

    assert await _Calls(guard, wait_seconds=0).call() is False

    assert guard.run_state.in_flight == 1
    holding.release.set()
    assert await first is True


async def test_another_runs_reservation_never_holds_a_call_back() -> None:
    """Each run has its own reservations - another organization's run never shares them."""
    ours = _Calls(_guard(_run_cap(Decimal("0.20")), _entry()))
    theirs = _Calls(_guard(_run_cap(Decimal("0.20")), _entry()))

    (our_first,) = await ours.start(1)
    (their_first,) = await theirs.start(1)
    assert (ours.ran, theirs.ran) == (1, 1)

    ours.release.set()
    theirs.release.set()
    assert await asyncio.gather(our_first, their_first) == [True, True]


async def test_a_cap_already_reached_admits_nothing() -> None:
    guard = _guard(_run_cap(REQUEST), _entry())

    assert await _Calls(guard).call() is False


async def test_incomplete_custom_pricing_admits_nothing() -> None:
    guard = _guard(_run_cap(Decimal(100)), _entry(Decimal(0), custom_pricing=True, priced=False))

    assert await _Calls(guard).call() is False


async def test_without_a_cap_or_a_guard_a_call_is_admitted_and_holds_nothing() -> None:
    uncapped = BudgetGuard(ledger=SpendLedger())
    async with uncapped.ambient_admission(wait_seconds=5.0) as admitted:
        assert admitted
        assert uncapped.run_state.in_flight == 0

    async with ambient_call_admission(wait_seconds=5.0) as admitted:
        assert admitted


async def test_the_active_guard_admits_through_the_module_function() -> None:
    guard = _guard(_run_cap(REQUEST), _entry())

    with guarded_by(guard):
        async with ambient_call_admission(wait_seconds=5.0) as admitted:
            assert not admitted


class _Answering:
    """An auxiliary model that answers once released, and the most calls it had at once."""

    USAGE = RequestUsage(input_tokens=100, output_tokens=7)

    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.now = 0
        self.most = 0
        self.answered = 0

    async def __call__(self, _messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        self.now += 1
        self.most = max(self.most, self.now)
        await self.release.wait()
        self.now -= 1
        self.answered += 1
        return ModelResponse(parts=[TextPart("ok")], usage=self.USAGE)

    def ctx(self) -> RunContext[None]:
        model = FunctionModel(self, model_name="gpt-4o")
        return RunContext(deps=None, model=model, usage=RunUsage(), agent=Agent(model))


def _one_request() -> SpendEntry:
    return SpendLedger().record("gpt-4o", _Answering.USAGE)


async def _ask(ctx: RunContext[None]) -> bool:
    try:
        await run_ambient_agent(ctx, output_type=str, user_prompt="summarise")
    except AmbientCallSkipped:
        return False
    return True


async def test_a_judge_like_fan_out_spends_at_most_the_cap() -> None:
    """Room for one request: one is asked, the rest are skipped as at an exhausted budget."""
    one = _one_request()
    assert one.cost_usd > 0
    guard = _guard(_run_cap(one.cost_usd * 2), _one_request())
    answering = _Answering()
    ctx = answering.ctx()

    with guarded_by(guard), metered_by(guard.ledger):
        tasks = [asyncio.create_task(_ask(ctx)) for _ in range(5)]
        await asyncio.sleep(0.05)
        answering.release.set()
        results = await asyncio.gather(*tasks)

    assert results.count(True) == 1
    assert answering.most == 1
    assert guard.ledger.total_usd == one.cost_usd * 2


async def test_a_fan_out_far_from_its_cap_is_asked_all_at_once() -> None:
    guard = _guard(_run_cap(Decimal(100)), _one_request())
    answering = _Answering()
    ctx = answering.ctx()

    with guarded_by(guard), metered_by(guard.ledger):
        tasks = [asyncio.create_task(_ask(ctx)) for _ in range(5)]
        await asyncio.sleep(0.05)
        assert answering.most == 5
        answering.release.set()
        assert await asyncio.gather(*tasks) == [True] * 5


async def test_a_call_waits_for_room_no_longer_than_its_request_timeout() -> None:
    guard = _guard(_run_cap(_one_request().cost_usd * 2), _one_request())
    answering = _Answering()
    ctx = answering.ctx()

    with guarded_by(guard), metered_by(guard.ledger):
        first = asyncio.create_task(_ask(ctx))
        await asyncio.sleep(0.05)
        assert await _ask(replace(ctx, model_settings=ModelSettings(timeout=0.01))) is False
        answering.release.set()
        assert await first is True
