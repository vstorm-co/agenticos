"""The sweep that reads calendars into *In a meeting* (#3902)."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.services.calendar_presence import CalendarAccount, CalendarHolder
from app.worker.tasks import presence_tasks

pytestmark = pytest.mark.anyio

ACCOUNT = CalendarAccount(provider="google", name="Work", email=None)


def _holders(count: int) -> list[CalendarHolder]:
    return [CalendarHolder(uuid4(), uuid4(), (ACCOUNT,)) for _ in range(count)]


@pytest.fixture
def sessions() -> Iterator[list[object]]:
    opened: list[object] = []

    @asynccontextmanager
    async def worker_db() -> AsyncIterator[object]:
        session = object()
        opened.append(session)
        yield session

    with (
        patch.object(presence_tasks, "get_worker_db_context", worker_db),
        patch.object(presence_tasks.meeting_presence, "connect_in_worker", AsyncMock()),
        patch.object(presence_tasks.change_feed, "connect_in_worker", AsyncMock()),
    ):
        yield opened


async def test_each_person_is_read_in_a_session_of_their_own_and_counted(
    sessions: list[object],
) -> None:
    holders = _holders(3)
    answers = dict(zip(holders, ["meeting", "free", "meeting"], strict=True))

    async def read(holder: CalendarHolder, *, now: object) -> str:
        return answers[holder]

    service = MagicMock(holders=AsyncMock(return_value=holders), read=AsyncMock(side_effect=read))
    with (
        patch.object(presence_tasks, "CalendarPresenceService", return_value=service) as built,
        patch.object(presence_tasks, "datetime") as clock,
    ):
        start = datetime.now(UTC)
        clock.now.side_effect = [start + timedelta(seconds=i) for i in range(len(holders))]
        assert await presence_tasks.read_calendar_presence() == {"meeting": 2, "free": 1}

    # One to list, then one per person.
    assert [call.args[0] for call in built.call_args_list] == sessions
    assert len(sessions) == 4
    assert {call.args[0] for call in service.read.await_args_list} == set(holders)
    assert len({call.kwargs["now"] for call in service.read.await_args_list}) == len(holders)


async def test_a_slow_calendar_holds_back_nobody_else(
    sessions: list[object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex on #3945: read one after another, a provider timing out for a few
    people used up the tick before the rest were reached, on every tick."""
    monkeypatch.setattr(presence_tasks, "PERSON_DEADLINE_SECONDS", 0.05)
    holders = _holders(2 * presence_tasks.READ_CONCURRENCY + 1)
    slow = set(holders[: presence_tasks.READ_CONCURRENCY])
    reading = 0
    most = 0

    async def read(holder: CalendarHolder, *, now: object) -> str:
        nonlocal reading, most
        reading += 1
        most = max(most, reading)
        try:
            if holder in slow:
                await asyncio.sleep(10)
            await asyncio.sleep(0)
            return "free"
        finally:
            reading -= 1

    service = MagicMock(holders=AsyncMock(return_value=holders), read=AsyncMock(side_effect=read))
    with patch.object(presence_tasks, "CalendarPresenceService", return_value=service):
        counts = await presence_tasks.read_calendar_presence()

    assert counts == {"unreadable": len(slow), "free": len(holders) - len(slow)}
    assert most == presence_tasks.READ_CONCURRENCY


async def test_nobody_to_read_reads_nothing(sessions: list[object]) -> None:
    service = MagicMock(holders=AsyncMock(return_value=[]), read=AsyncMock())
    with patch.object(presence_tasks, "CalendarPresenceService", return_value=service):
        assert await presence_tasks.read_calendar_presence() == {}

    service.read.assert_not_awaited()
