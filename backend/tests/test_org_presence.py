"""Who has the console open in an organization (#3902).

Redis is an in-memory stand-in: a key per person with the lifetime it was given,
and a clock the test moves to let those lifetimes run out.
"""

from collections.abc import Iterator
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest

from app.clients.redis import RedisClient
from app.services import org_presence, redis_view

pytestmark = pytest.mark.anyio


class _Store:
    def __init__(self) -> None:
        self.now = 0.0
        self.values: dict[str, tuple[str, float]] = {}
        self.fail = False
        self.reads = 0

    def _live(self, key: str) -> str | None:
        held = self.values.get(key)
        if held is None or held[1] <= self.now:
            return None
        return held[0]

    async def set(self, key: str, value: str, *, ex: int, get: bool) -> str | None:
        if self.fail:
            raise ConnectionError("redis went away")
        assert get
        before = self._live(key)
        self.values[key] = (value, self.now + ex)
        return before

    async def mget(self, keys: list[str]) -> list[str | None]:
        if self.fail:
            raise ConnectionError("redis went away")
        self.reads += 1
        return [self._live(key) for key in keys]


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Store]:
    # Failures are logged once a minute per kind; another test's must not hide this one's.
    monkeypatch.setattr(redis_view, "_logged_at", {})
    store = _Store()
    client = MagicMock(spec=RedisClient)
    client.raw = store
    org_presence.configure(client)
    yield store
    org_presence.configure(None)


ORG = uuid4()


class TestOnline:
    async def test_a_heartbeat_makes_a_person_online_and_says_they_just_arrived(
        self, store: _Store
    ) -> None:
        anna, kacper = uuid4(), uuid4()

        assert await org_presence.seen(ORG, anna) is True
        assert await org_presence.online(ORG, [anna, kacper]) == {anna}

    async def test_a_later_heartbeat_is_no_arrival(self, store: _Store) -> None:
        anna = uuid4()
        await org_presence.seen(ORG, anna)
        store.now += org_presence.HEARTBEAT_SECONDS

        # A second tab or the next beat keeps them here without announcing it again.
        assert await org_presence.seen(ORG, anna) is False

    async def test_a_person_turns_offline_five_minutes_after_their_last_heartbeat(
        self, store: _Store
    ) -> None:
        anna = uuid4()
        await org_presence.seen(ORG, anna)

        store.now += org_presence.ONLINE_FOR - 1
        assert await org_presence.online(ORG, [anna]) == {anna}

        store.now += 1
        assert await org_presence.online(ORG, [anna]) == set()
        # Back after a gap: an arrival again.
        assert await org_presence.seen(ORG, anna) is True

    async def test_heartbeats_keep_a_person_online_past_the_lifetime(self, store: _Store) -> None:
        anna = uuid4()
        for _ in range(30):
            await org_presence.seen(ORG, anna)
            store.now += org_presence.HEARTBEAT_SECONDS

        assert await org_presence.online(ORG, [anna]) == {anna}

    @pytest.mark.security
    async def test_a_person_online_in_one_organization_is_not_online_in_another(
        self, store: _Store
    ) -> None:
        anna, elsewhere = uuid4(), uuid4()
        await org_presence.seen(elsewhere, anna)

        assert await org_presence.online(ORG, [anna]) == set()

    async def test_asking_about_nobody_does_not_reach_redis(self, store: _Store) -> None:
        assert await org_presence.online(ORG, []) == set()
        assert store.reads == 0


class TestWithoutRedis:
    async def test_without_redis_nobody_is_online_and_nothing_fails(self) -> None:
        org_presence.configure(None)
        anna: UUID = uuid4()

        assert await org_presence.seen(ORG, anna) is False
        assert await org_presence.online(ORG, [anna]) == set()

    async def test_a_failing_redis_is_logged_and_reads_as_nobody_online(
        self, store: _Store, caplog: pytest.LogCaptureFixture
    ) -> None:
        store.fail = True
        anna = uuid4()

        assert await org_presence.seen(ORG, anna) is False
        assert await org_presence.online(ORG, [anna]) == set()
        assert "org_presence_heartbeat_failed" in caplog.text
        assert "org_presence_read_failed" in caplog.text
