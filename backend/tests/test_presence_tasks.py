"""The sweep that reads calendars into *In a meeting* (#3902)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.services.calendar_presence import CalendarAccount, CalendarHolder
from app.worker.tasks import presence_tasks

pytestmark = pytest.mark.anyio

ACCOUNT = CalendarAccount(provider="google", name="Work", email=None)


async def test_each_person_is_read_in_a_session_of_their_own_and_counted() -> None:
    holders = [CalendarHolder(uuid4(), uuid4(), (ACCOUNT,)) for _ in range(3)]
    sessions: list[object] = []

    @asynccontextmanager
    async def worker_db() -> AsyncIterator[object]:
        session = object()
        sessions.append(session)
        yield session

    service = MagicMock(
        holders=AsyncMock(return_value=holders),
        read=AsyncMock(side_effect=["meeting", "free", "meeting"]),
    )
    with (
        patch.object(presence_tasks, "get_worker_db_context", worker_db),
        patch.object(presence_tasks, "CalendarPresenceService", return_value=service) as built,
        patch.object(presence_tasks.meeting_presence, "connect_in_worker", AsyncMock()) as kept,
        patch.object(presence_tasks.change_feed, "connect_in_worker", AsyncMock()) as feed,
    ):
        assert await presence_tasks.read_calendar_presence() == {"meeting": 2, "free": 1}

    kept.assert_awaited_once()
    feed.assert_awaited_once()
    # One to list, then one per person.
    assert [call.args[0] for call in built.call_args_list] == sessions
    assert len(sessions) == 4
    assert [call.args[0] for call in service.read.await_args_list] == holders
    times = {call.kwargs["now"] for call in service.read.await_args_list}
    assert len(times) == 1
