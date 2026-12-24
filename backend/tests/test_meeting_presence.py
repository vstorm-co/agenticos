"""The end of the meeting a person is in, as their calendar last said (#3902).

Redis is an in-memory stand-in that keeps each key's own lifetime, so a test can
see a reading outlive the sweep that wrote it by a bounded time and no longer.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.clients.redis import RedisClient
from app.services import meeting_presence, redis_view

pytestmark = pytest.mark.anyio

ORG = uuid4()
OTHER_ORG = uuid4()
ANNA = uuid4()
PIOTR = uuid4()
NOW = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)


class _Store:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.lifetimes: dict[str, int] = {}
        self.fail = False
        self.reads = 0

    def _check(self) -> None:
        if self.fail:
            raise ConnectionError("redis went away")

    async def set(self, key: str, value: str, *, ex: int, get: bool) -> str | None:
        self._check()
        before = self.values.get(key)
        self.values[key] = value
        self.lifetimes[key] = ex
        return before if get else None

    async def delete(self, key: str) -> int:
        self._check()
        self.lifetimes.pop(key, None)
        return 1 if self.values.pop(key, None) is not None else 0

    async def mget(self, keys: list[str]) -> list[str | None]:
        self._check()
        self.reads += 1
        return [self.values.get(key) for key in keys]


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Store]:
    # Failures are logged once a minute per kind; another test's must not hide this one's.
    monkeypatch.setattr(redis_view, "_logged_at", {})
    store = _Store()
    client = MagicMock(spec=RedisClient)
    client.raw = store
    meeting_presence.configure(client)
    yield store
    meeting_presence.configure(None)


async def test_a_meeting_is_kept_until_it_ends_and_read_back(store: _Store) -> None:
    ends = NOW + timedelta(minutes=40)

    assert await meeting_presence.mark(ORG, ANNA, ends, now=NOW) is True

    assert await meeting_presence.ending(ORG, [ANNA, PIOTR], now=NOW) == {ANNA: ends}


async def test_a_reading_outlives_its_sweep_by_a_bounded_time_and_no_longer(store: _Store) -> None:
    """A long meeting is not kept to its end: an account that was disconnected is
    never read again, and its last reading must not show for the rest of the day."""
    await meeting_presence.mark(ORG, ANNA, NOW + timedelta(hours=6), now=NOW)
    await meeting_presence.mark(ORG, PIOTR, NOW + timedelta(minutes=3), now=NOW)

    lifetimes = sorted(store.lifetimes.values())
    assert lifetimes == [180, meeting_presence.KEPT_FOR]


async def test_the_same_meeting_read_again_is_not_news(store: _Store) -> None:
    ends = NOW + timedelta(minutes=40)
    await meeting_presence.mark(ORG, ANNA, ends, now=NOW)

    assert await meeting_presence.mark(ORG, ANNA, ends, now=NOW + timedelta(minutes=5)) is False
    assert await meeting_presence.mark(ORG, ANNA, ends + timedelta(minutes=15), now=NOW) is True


async def test_a_meeting_already_over_is_not_kept(store: _Store) -> None:
    assert await meeting_presence.mark(ORG, ANNA, NOW, now=NOW) is False

    assert store.values == {}


async def test_a_reading_whose_end_has_passed_is_not_read(store: _Store) -> None:
    await meeting_presence.mark(ORG, ANNA, NOW + timedelta(minutes=10), now=NOW)

    assert await meeting_presence.ending(ORG, [ANNA], now=NOW + timedelta(minutes=10)) == {}


async def test_a_meeting_belongs_to_one_organization(store: _Store) -> None:
    await meeting_presence.mark(ORG, ANNA, NOW + timedelta(minutes=10), now=NOW)

    assert await meeting_presence.ending(OTHER_ORG, [ANNA], now=NOW) == {}


async def test_clearing_says_whether_there_was_a_meeting_to_clear(store: _Store) -> None:
    await meeting_presence.mark(ORG, ANNA, NOW + timedelta(minutes=10), now=NOW)

    assert await meeting_presence.clear(ORG, ANNA) is True
    assert await meeting_presence.clear(ORG, ANNA) is False
    assert await meeting_presence.ending(ORG, [ANNA], now=NOW) == {}


async def test_a_value_that_is_not_a_time_is_left_out(store: _Store) -> None:
    store.values[f"presence:meeting:{ORG}:{ANNA}"] = "soon"

    assert await meeting_presence.ending(ORG, [ANNA], now=NOW) == {}


async def test_nobody_is_asked_about_without_a_question(store: _Store) -> None:
    assert await meeting_presence.ending(ORG, [], now=NOW) == {}

    assert store.reads == 0


async def test_without_redis_nobody_is_in_a_meeting_and_nothing_raises() -> None:
    meeting_presence.configure(None)

    assert await meeting_presence.mark(ORG, ANNA, NOW + timedelta(minutes=5), now=NOW) is False
    assert await meeting_presence.clear(ORG, ANNA) is False
    assert await meeting_presence.ending(ORG, [ANNA], now=NOW) == {}


async def test_a_redis_failure_is_logged_and_answered_as_nothing(
    store: _Store, caplog: pytest.LogCaptureFixture
) -> None:
    store.fail = True

    assert await meeting_presence.mark(ORG, ANNA, NOW + timedelta(minutes=5), now=NOW) is False
    assert await meeting_presence.clear(ORG, ANNA) is False
    assert await meeting_presence.ending(ORG, [ANNA], now=NOW) == {}
    for event in ("mark", "clear", "read"):
        assert f"meeting_presence_{event}_failed" in caplog.text


async def test_a_worker_connects_once(monkeypatch: pytest.MonkeyPatch) -> None:
    client = MagicMock(spec=RedisClient)
    client.connect = AsyncMock()
    monkeypatch.setattr(meeting_presence, "RedisClient", MagicMock(return_value=client))
    meeting_presence.configure(None)
    try:
        await meeting_presence.connect_in_worker()
        await meeting_presence.connect_in_worker()
    finally:
        meeting_presence.configure(None)

    client.connect.assert_awaited_once()
