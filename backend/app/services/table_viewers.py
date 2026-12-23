"""Who has a table open, and which record and cell they are on (#3902).

`chat_room` knows who has one conversation open; this knows who is looking at a
table, so the others can read "Anna is viewing this table" or "Anna is editing
the cell Due at" instead of finding out from a conflict. The console's live-update
socket (`/ws/events`) says where its tab is whenever that changes and every
`HEARTBEAT_SECONDS` while it stays (`change_feed`), and the access check is made
there, before anything is kept.

One hash per table, one entry per socket, so a person with the table open in two
tabs stays here when they close one. An entry counts for `VIEWING_FOR` after its
socket last spoke: a tab that died without saying goodbye drops out on its own,
and the hash itself expires once nobody has spoken for a while.

Redis rather than the process, as `chat_room` says: the sockets are on whichever
API instance the load balancer chose. Each call is bounded and its failures are
logged once a while (`redis_view`); who else is here is a view, and a table works
without it.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from uuid import UUID

from app.clients.redis import RedisClient
from app.services import redis_view

logger = logging.getLogger(__name__)

VIEWING_FOR = 45
"""Seconds a socket counts as here after it last said where it is."""

HEARTBEAT_SECONDS = 20
"""How often an open tab says it is still here - well inside `VIEWING_FOR`."""

FORGOTTEN_AFTER = VIEWING_FOR * 2
"""Seconds after which a silent socket's entry is dropped as the table is read.

A socket whose leave never arrived - its replica died, or Redis was away - would
otherwise stay for as long as anybody else keeps the table open, since each of
their heartbeats renews the whole hash's lifetime. Well past `VIEWING_FOR`, so a
heartbeat still on its way finds its entry.
"""

_redis: RedisClient | None = None


@dataclass(frozen=True)
class Viewing:
    """Where one person is in a table: the table, a record in it, a cell of that record."""

    user_id: UUID
    record_id: UUID | None
    column_id: UUID | None


def configure(redis: RedisClient | None) -> None:
    """Hand over the shared Redis client, or withdraw it with `None`."""
    global _redis
    _redis = redis


def _key(table_id: UUID) -> str:
    return f"table:{table_id}:viewers"


def _entry(user_id: UUID, socket: str) -> str:
    return f"{user_id}:{socket}"


def _place(value: str | bytes | None) -> tuple[float, UUID | None, UUID | None] | None:
    """When an entry last spoke and where it was, or `None` for one it cannot read."""
    if value is None:
        return None
    try:
        held = json.loads(value)
        record, column = held.get("record_id"), held.get("column_id")
        return (
            float(held["at"]),
            UUID(record) if record else None,
            UUID(column) if column else None,
        )
    except ValueError, TypeError, KeyError, AttributeError:
        return None


async def view(
    table_id: UUID,
    user_id: UUID,
    socket: str,
    *,
    record_id: UUID | None,
    column_id: UUID | None,
) -> bool:
    """Count this socket's person as here, on this record and cell. Also the heartbeat.

    True when that is news to the others - an arrival, or a move to another record
    or cell - and False for a heartbeat that changes nothing, and when Redis cannot
    say. Never raises.
    """
    if _redis is None:
        return False
    now = time.time()
    value = json.dumps(
        {
            "at": now,
            "record_id": str(record_id) if record_id else None,
            "column_id": str(column_id) if column_id else None,
        }
    )
    try:
        # One transaction: a Redis that went away between the write and the
        # lifetime would leave the hash, and the ids in it, kept for good.
        async with (
            asyncio.timeout(redis_view.TIMEOUT_SECONDS),
            _redis.raw.pipeline(transaction=True) as pipe,
        ):
            pipe.hget(_key(table_id), _entry(user_id, socket))
            pipe.hset(_key(table_id), _entry(user_id, socket), value)
            pipe.expire(_key(table_id), VIEWING_FOR * 4)
            stored, _, _ = await pipe.execute()
        before = _place(stored)
    except Exception as error:
        redis_view.failed(logger, "table_viewers_view_failed", error)
        return False
    return before is None or before[0] < now - VIEWING_FOR or before[1:] != (record_id, column_id)


async def leave(table_id: UUID, user_id: UUID, socket: str) -> bool:
    """Stop counting this socket. True when it was here, which is news. Never raises.

    The person stays while another of their sockets has the table open.
    """
    if _redis is None:
        return False
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            removed = await _redis.raw.hdel(_key(table_id), _entry(user_id, socket))
    except Exception as error:
        redis_view.failed(logger, "table_viewers_leave_failed", error)
        return False
    return bool(removed)


async def viewers(table_id: UUID) -> list[Viewing]:
    """Who has the table open, each once, at the most telling of their open tabs.

    A cell being edited outranks an open record, which outranks the table alone,
    and among equals the tab that spoke last wins: every tab heartbeats, so the
    freshest is merely the one that ticked last, and an idle tab must not hide an
    edit in another. In the order they last spoke, most recent first. Nobody when
    Redis cannot say. The caller decides who may be told; this only reads.
    """
    if _redis is None:
        return []
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            seen = await _redis.raw.hgetall(_key(table_id))
    except Exception as error:
        redis_view.failed(logger, "table_viewers_read_failed", error)
        return []
    now = time.time()
    cutoff = now - VIEWING_FOR
    shown: dict[UUID, tuple[float, UUID | None, UUID | None]] = {}
    spoke: dict[UUID, float] = {}
    gone: dict[str, str] = {}
    for entry, value in seen.items():
        place = _place(str(value))
        try:
            person = UUID(str(entry).partition(":")[0])
        except ValueError:
            person = None
        if person is None or place is None or place[0] < now - FORGOTTEN_AFTER:
            gone[str(entry)] = str(value)
            continue
        if place[0] < cutoff:
            continue
        spoke[person] = max(place[0], spoke.get(person, place[0]))
        if person not in shown or _telling(place) > _telling(shown[person]):
            shown[person] = place
    if gone:
        await _forget(table_id, gone)
    return [
        Viewing(user_id=person, record_id=shown[person][1], column_id=shown[person][2])
        for person in sorted(shown, key=spoke.__getitem__, reverse=True)
    ]


_FORGET_UNCHANGED = """
local dropped = 0
for i = 1, #ARGV, 2 do
  if redis.call('HGET', KEYS[1], ARGV[i]) == ARGV[i + 1] then
    dropped = dropped + redis.call('HDEL', KEYS[1], ARGV[i])
  end
end
return dropped
"""
"""Delete each field only if it still holds the value read, in one step on the server."""


async def _forget(table_id: UUID, entries: dict[str, str]) -> None:
    """Drop entries no socket will speak for again, each as it was read.

    A tab suspended past `FORGOTTEN_AFTER` may wake and heartbeat between the read
    and the drop; its renewed entry holds a new value, so it stays. Never raises:
    the next read tries again.
    """
    assert _redis is not None
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            await _redis.raw.eval(
                _FORGET_UNCHANGED,
                1,
                _key(table_id),
                *(part for pair in entries.items() for part in pair),
            )
    except Exception as error:
        redis_view.failed(logger, "table_viewers_prune_failed", error)


def _telling(place: tuple[float, UUID | None, UUID | None]) -> tuple[int, float]:
    at, record, column = place
    return (2 if column else 1 if record else 0, at)
