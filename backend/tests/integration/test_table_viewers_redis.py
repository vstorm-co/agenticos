"""Dropping a stale viewer entry runs on a real Redis, as its Lua script does (#3902)."""

import uuid

import pytest

from app.clients.redis import RedisClient
from app.services import table_viewers

pytestmark = pytest.mark.anyio


async def test_only_an_entry_still_holding_what_was_read_is_dropped() -> None:
    redis = RedisClient()
    await redis.connect()
    table = uuid.uuid4()
    key = table_viewers._key(table)
    table_viewers.configure(redis)
    try:
        await redis.raw.hset(key, mapping={"stale:s": '{"at": 1}', "renewed:s": '{"at": 99}'})

        await table_viewers._forget(
            table, {"stale:s": '{"at": 1}', "renewed:s": '{"at": 1}', "absent:s": '{"at": 1}'}
        )

        assert await redis.raw.hgetall(key) == {"renewed:s": '{"at": 99}'}
    finally:
        table_viewers.configure(None)
        await redis.raw.delete(key)
        await redis.close()
