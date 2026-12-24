"""When the meeting a person is in ends, as their calendar last said (#3902).

`calendar_presence` reads each person's busy times with their own connected
account every few minutes and writes the end of the block they are in here;
`PresenceService` reads it to show them as *In a meeting* until then. Only the
end is kept, never a title, a place or who else is invited.

One key per person and organization, because a person's calendar account belongs
to the organization it was connected in. A reading lives until its meeting ends,
but never longer than `KEPT_FOR`: an account that was disconnected or revoked is
not read again, and its last reading must not show for the rest of the day.

Redis, as `org_presence` says, and for the same reasons. Each call is bounded and
its failures are logged once a while (`redis_view`); never raises.
"""

import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from app.clients.redis import RedisClient
from app.services import redis_view

logger = logging.getLogger(__name__)

KEPT_FOR = 15 * 60
"""Seconds a reading is kept at most, three sweeps, unless read again."""

_redis: RedisClient | None = None


def configure(redis: RedisClient | None) -> None:
    """Hand over the shared Redis client, or withdraw it with `None`."""
    global _redis
    _redis = redis


async def connect_in_worker() -> None:
    """Give the worker process its own client, once: the sweep writes here, and
    the worker ran none of the API's startup."""
    global _redis
    if _redis is not None:
        return
    client = RedisClient()
    await client.connect()
    _redis = client


def _key(organization_id: UUID, user_id: UUID) -> str:
    return f"presence:meeting:{organization_id}:{user_id}"


async def mark(organization_id: UUID, user_id: UUID, until: datetime, *, now: datetime) -> bool:
    """Keep that the person is in a meeting ending `until`.

    True when that is news - they were not in one, or it ends at another time - so
    the caller tells the organization. A meeting already over is not kept.
    """
    lasts = int((until - now).total_seconds())
    if _redis is None or lasts <= 0:
        return False
    value = until.isoformat()
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            before = await _redis.raw.set(
                _key(organization_id, user_id), value, ex=min(lasts, KEPT_FOR), get=True
            )
    except Exception as error:
        redis_view.failed(logger, "meeting_presence_mark_failed", error)
        return False
    return before != value


async def clear(organization_id: UUID, user_id: UUID) -> bool:
    """Forget the person's meeting. True when there was one to forget."""
    if _redis is None:
        return False
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            removed = await _redis.raw.delete(_key(organization_id, user_id))
    except Exception as error:
        redis_view.failed(logger, "meeting_presence_clear_failed", error)
        return False
    return removed > 0


async def ending(
    organization_id: UUID, user_ids: Sequence[UUID], *, now: datetime
) -> dict[UUID, datetime]:
    """When the meeting of each of `user_ids` who is in one ends, in one round trip.

    The caller decides who may be asked about; this only reads. Nobody, when Redis
    cannot say.
    """
    if _redis is None or not user_ids:
        return {}
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            values = await _redis.raw.mget([_key(organization_id, user_id) for user_id in user_ids])
    except Exception as error:
        redis_view.failed(logger, "meeting_presence_read_failed", error)
        return {}
    answer: dict[UUID, datetime] = {}
    for user_id, value in zip(user_ids, values, strict=True):
        until = _moment(value)
        if until is not None and until > now:
            answer[user_id] = until
    return answer


def _moment(value: str | bytes | None) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.fromisoformat(value.decode() if isinstance(value, bytes) else value)
    except ValueError:
        return None
