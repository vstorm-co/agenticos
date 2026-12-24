"""Who has the console open in an organization, as of their last heartbeat (#3902).

`chat_room` knows who has one conversation open; this knows whether a person is
in the console at all. The console's live-update socket (`/ws/events`) is open on
every page, so while it is, the server says so here every `HEARTBEAT_SECONDS`
(`change_feed.keep_present`) - the browser sends nothing, and a tab throttled in
the background still counts.

One key per person and organization, refreshed by every heartbeat from any of
their tabs and expiring `ONLINE_FOR` after the last one. A closed tab is not
removed: the person turns offline when the lifetime runs out, so a reload or a
switch of organization does not flicker, and a process that died without
cleaning up leaves nothing behind. The key is per organization because a person
seen in one is online only in the ones they have open.

Redis rather than the process, as `chat_room` says: the sockets are on whichever
API instance the load balancer chose. Each call is bounded and its failures are
logged once a while (`redis_view`); presence is a view, and the console works
without it.
"""

import asyncio
import logging
import time
from collections.abc import Sequence
from uuid import UUID

from app.clients.redis import RedisClient
from app.services import redis_view

logger = logging.getLogger(__name__)

ONLINE_FOR = 300
"""Seconds a person stays online after their last heartbeat."""

HEARTBEAT_SECONDS = 20
"""How often an open console socket says its person is still here."""

_redis: RedisClient | None = None


def configure(redis: RedisClient | None) -> None:
    """Hand over the shared Redis client, or withdraw it with `None`."""
    global _redis
    _redis = redis


def _key(organization_id: UUID, user_id: UUID) -> str:
    return f"presence:{organization_id}:{user_id}"


async def seen(organization_id: UUID, user_id: UUID) -> bool:
    """Count the person as online for another `ONLINE_FOR`. The heartbeat. Never raises.

    True when they were not online before this call - an arrival worth telling the
    organization about. False for every later heartbeat, and when Redis cannot say.
    """
    if _redis is None:
        return False
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            before = await _redis.raw.set(
                _key(organization_id, user_id), str(time.time()), ex=ONLINE_FOR, get=True
            )
    except Exception as error:
        redis_view.failed(logger, "org_presence_heartbeat_failed", error)
        return False
    return before is None


async def online(organization_id: UUID, user_ids: Sequence[UUID]) -> set[UUID]:
    """Which of `user_ids` are online in this organization, in one round trip.

    The caller decides who may be asked about; this only reads. Nobody, when Redis
    cannot say.
    """
    if _redis is None or not user_ids:
        return set()
    try:
        async with asyncio.timeout(redis_view.TIMEOUT_SECONDS):
            values = await _redis.raw.mget([_key(organization_id, user_id) for user_id in user_ids])
    except Exception as error:
        redis_view.failed(logger, "org_presence_read_failed", error)
        return set()
    return {user_id for user_id, value in zip(user_ids, values, strict=True) if value is not None}
