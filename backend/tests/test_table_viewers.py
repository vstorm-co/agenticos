"""Who has a table, one of its records or one of its cells open (#3902).

Redis is an in-memory stand-in: one hash per table, the lifetime it was given,
and a clock the test moves to let a socket that stopped saying so drop out.
"""

from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from app.clients.redis import RedisClient
from app.services import redis_view, table_viewers
from app.services.table_viewers import Viewing

pytestmark = pytest.mark.anyio

TABLE = uuid4()
RECORD = uuid4()
COLUMN = uuid4()


class _Transaction:
    """A MULTI/EXEC: the commands are queued and run together at `execute`."""

    def __init__(self, store: _Store) -> None:
        self.store = store
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    async def __aenter__(self) -> _Transaction:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    def hget(self, *args: object) -> _Transaction:
        self.calls.append(("hget", args))
        return self

    def hset(self, *args: object) -> _Transaction:
        self.calls.append(("hset", args))
        return self

    def expire(self, *args: object) -> _Transaction:
        self.calls.append(("expire", args))
        return self

    async def execute(self) -> list[object]:
        if self.store.fail:
            raise ConnectionError("redis went away")
        self.store.transactions.append([name for name, _ in self.calls])
        return [await getattr(self.store, name)(*args) for name, args in self.calls]


class _Store:
    def __init__(self) -> None:
        self.now = 1000.0
        self.hashes: dict[str, dict[str, str]] = {}
        self.transactions: list[list[str]] = []
        self.lifetimes: dict[str, int] = {}
        self.fail = False

    def _check(self) -> None:
        if self.fail:
            raise ConnectionError("redis went away")

    def pipeline(self, *, transaction: bool) -> _Transaction:
        assert transaction
        return _Transaction(self)

    async def hget(self, key: str, field: str) -> str | None:
        self._check()
        return self.hashes.get(key, {}).get(field)

    async def hset(self, key: str, field: str, value: str) -> int:
        self._check()
        self.hashes.setdefault(key, {})[field] = value
        return 1

    async def hdel(self, key: str, *fields: str) -> int:
        self._check()
        held = self.hashes.get(key, {})
        return sum(held.pop(field, None) is not None for field in fields)

    async def eval(self, script: str, keys: int, key: str, *pairs: str) -> int:
        """`table_viewers._FORGET_UNCHANGED`: delete each field still holding its value."""
        self._check()
        assert keys == 1 and script == table_viewers._FORGET_UNCHANGED
        held = self.hashes.get(key, {})
        dropped = 0
        for field, value in zip(pairs[::2], pairs[1::2], strict=True):
            if held.get(field) == value:
                del held[field]
                dropped += 1
        return dropped

    async def hgetall(self, key: str) -> dict[str, str]:
        self._check()
        return dict(self.hashes.get(key, {}))

    async def expire(self, key: str, seconds: int) -> bool:
        self._check()
        self.lifetimes[key] = seconds
        return True


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Store]:
    # Failures are logged once a minute per kind; another test's must not hide this one's.
    monkeypatch.setattr(redis_view, "_logged_at", {})
    store = _Store()
    monkeypatch.setattr(table_viewers, "time", SimpleNamespace(time=lambda: store.now))
    client = MagicMock(spec=RedisClient)
    client.raw = store
    table_viewers.configure(client)
    yield store
    table_viewers.configure(None)


async def _view(
    person: UUID,
    socket: str = "s1",
    *,
    record_id: UUID | None = None,
    column_id: UUID | None = None,
) -> bool:
    return await table_viewers.view(TABLE, person, socket, record_id=record_id, column_id=column_id)


async def test_an_arrival_and_every_move_are_news_but_a_heartbeat_is_not(store: _Store) -> None:
    person = uuid4()

    assert await _view(person)
    assert not await _view(person)
    assert await _view(person, record_id=RECORD)
    assert await _view(person, record_id=RECORD, column_id=COLUMN)
    assert not await _view(person, record_id=RECORD, column_id=COLUMN)
    assert await _view(person, record_id=RECORD)
    assert store.lifetimes[f"table:{TABLE}:viewers"] == table_viewers.VIEWING_FOR * 4


async def test_each_person_is_listed_once_where_they_last_were(store: _Store) -> None:
    anna, piotr = uuid4(), uuid4()
    await _view(anna, "tab-1")
    store.now += 1
    await _view(anna, "tab-2", record_id=RECORD, column_id=COLUMN)
    await _view(piotr)

    assert await table_viewers.viewers(TABLE) == [
        Viewing(user_id=anna, record_id=RECORD, column_id=COLUMN),
        Viewing(user_id=piotr, record_id=None, column_id=None),
    ]


async def test_a_socket_that_stopped_saying_so_drops_out_and_coming_back_is_news(
    store: _Store,
) -> None:
    anna, piotr = uuid4(), uuid4()
    await _view(anna)
    store.now += table_viewers.VIEWING_FOR - 1
    await _view(piotr)
    store.now += 2

    assert await table_viewers.viewers(TABLE) == [
        Viewing(user_id=piotr, record_id=None, column_id=None)
    ]
    assert await _view(anna)


async def test_leaving_keeps_the_person_while_another_tab_of_theirs_is_open(
    store: _Store,
) -> None:
    anna = uuid4()
    await _view(anna, "tab-1")
    await _view(anna, "tab-2")

    assert await table_viewers.leave(TABLE, anna, "tab-1")
    assert [viewing.user_id for viewing in await table_viewers.viewers(TABLE)] == [anna]
    assert await table_viewers.leave(TABLE, anna, "tab-2")
    assert await table_viewers.viewers(TABLE) == []
    assert not await table_viewers.leave(TABLE, anna, "tab-2")


async def test_an_entry_it_cannot_read_is_skipped(store: _Store) -> None:
    anna = uuid4()
    await _view(anna)
    store.hashes[f"table:{TABLE}:viewers"].update(
        {"not-a-person:s": '{"at": 1000}', f"{uuid4()}:s": "not json", f"{uuid4()}:t": "[]"}
    )

    assert [viewing.user_id for viewing in await table_viewers.viewers(TABLE)] == [anna]


async def test_entries_long_gone_or_unreadable_are_dropped_as_the_table_is_read(
    store: _Store,
) -> None:
    """Codex on #3945: a socket whose leave never arrived - a replica died, or
    Redis was away - stays in the hash, whose lifetime every other viewer's
    heartbeat renews, so it is dropped once it is well past counting."""
    anna, piotr, gone = uuid4(), uuid4(), uuid4()
    await _view(gone, "dead", record_id=RECORD, column_id=COLUMN)
    store.now += table_viewers.FORGOTTEN_AFTER + 1
    await _view(anna)
    key = f"table:{TABLE}:viewers"
    store.hashes[key].update({"not-a-person:s": '{"at": 1000}', f"{piotr}:s": "not json"})

    assert [viewing.user_id for viewing in await table_viewers.viewers(TABLE)] == [anna]

    assert list(store.hashes[key]) == [f"{anna}:s1"]


async def test_a_tab_that_wakes_up_while_the_table_is_read_is_not_dropped(
    store: _Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex on #3945: a suspended tab's entry is old enough to drop when the read
    takes its snapshot, and its heartbeat lands before the drop; only the entry as
    it was read may go, so the renewed one stays."""
    anna = uuid4()
    await _view(anna, "asleep", record_id=RECORD, column_id=COLUMN)
    store.now += table_viewers.FORGOTTEN_AFTER + 1
    read = store.hgetall

    async def read_then_wake(key: str) -> dict[str, str]:
        snapshot = await read(key)
        await _view(anna, "asleep", record_id=RECORD, column_id=COLUMN)
        return snapshot

    monkeypatch.setattr(store, "hgetall", read_then_wake)

    assert await table_viewers.viewers(TABLE) == []

    monkeypatch.setattr(store, "hgetall", read)
    assert await table_viewers.viewers(TABLE) == [
        Viewing(user_id=anna, record_id=RECORD, column_id=COLUMN)
    ]


async def test_a_socket_only_just_stale_is_kept_for_its_heartbeat_to_come_back(
    store: _Store,
) -> None:
    anna = uuid4()
    await _view(anna)
    store.now += table_viewers.VIEWING_FOR + 1

    assert await table_viewers.viewers(TABLE) == []

    assert list(store.hashes[f"table:{TABLE}:viewers"]) == [f"{anna}:s1"]


async def test_dropping_old_entries_failing_still_answers_who_is_here(
    store: _Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    anna = uuid4()
    await _view(anna, "dead")
    store.now += table_viewers.FORGOTTEN_AFTER + 1
    await _view(anna, "live")
    monkeypatch.setattr(store, "eval", AsyncMock(side_effect=ConnectionError("redis went away")))

    assert [viewing.user_id for viewing in await table_viewers.viewers(TABLE)] == [anna]


async def test_redis_failing_says_nobody_is_here_and_never_raises(
    store: _Store, caplog: pytest.LogCaptureFixture
) -> None:
    store.fail = True

    assert not await _view(uuid4())
    assert not await table_viewers.leave(TABLE, uuid4(), "s1")
    assert await table_viewers.viewers(TABLE) == []
    assert "table_viewers_view_failed" in caplog.text


async def test_a_place_is_written_with_its_lifetime_in_one_transaction(store: _Store) -> None:
    """Written apart, a Redis that went away between the two would leave the hash
    with no lifetime, and the ids in it kept for good."""
    await _view(uuid4())

    assert store.transactions == [["hget", "hset", "expire"]]
    assert store.lifetimes == {f"table:{TABLE}:viewers": table_viewers.VIEWING_FOR * 4}


async def test_without_redis_nothing_is_kept() -> None:
    assert not await _view(uuid4())
    assert not await table_viewers.leave(TABLE, uuid4(), "s1")
    assert await table_viewers.viewers(TABLE) == []


async def test_an_older_tab_does_not_hide_where_the_person_is_now(store: _Store) -> None:
    anna = uuid4()
    store.now = 1001.0
    await _view(anna, "new-tab", record_id=RECORD)
    store.now = 1000.0
    await _view(anna, "old-tab")
    store.now = 1002.0

    assert await table_viewers.viewers(TABLE) == [
        Viewing(user_id=anna, record_id=RECORD, column_id=None)
    ]


async def test_an_idle_tab_s_heartbeat_does_not_hide_an_edit_in_another(store: _Store) -> None:
    """Codex on #3945: every heartbeat is fresh, so the newest entry is whichever
    tab ticked last, not where the person is working."""
    anna, piotr = uuid4(), uuid4()
    await _view(anna, "editing", record_id=RECORD, column_id=COLUMN)
    store.now += 1
    await _view(piotr)
    store.now += 1
    await _view(anna, "idle")

    assert await table_viewers.viewers(TABLE) == [
        Viewing(user_id=anna, record_id=RECORD, column_id=COLUMN),
        Viewing(user_id=piotr, record_id=None, column_id=None),
    ]


async def test_a_record_open_in_one_tab_outranks_the_table_in_another(store: _Store) -> None:
    anna = uuid4()
    await _view(anna, "record", record_id=RECORD)
    store.now += 1
    await _view(anna, "table")

    assert await table_viewers.viewers(TABLE) == [
        Viewing(user_id=anna, record_id=RECORD, column_id=None)
    ]
