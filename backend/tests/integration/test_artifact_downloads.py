"""Atomic App download admission and disconnect cleanup against real Redis."""

from uuid import uuid4

import pytest

from app.clients.redis import RedisClient

pytestmark = pytest.mark.anyio


@pytest.mark.security
async def test_byte_reservations_are_idempotent_and_cannot_refund_a_new_window() -> None:
    client = RedisClient()
    await client.connect()
    key = f"test:artifact_bytes:{uuid4()}"
    try:
        if not await client.ping():
            pytest.skip("No Redis reachable")

        async def reserve(token: str, amount: int) -> bool:
            return await client.reserve_bytes(key, token, amount=amount, maximum=10, ttl=60)

        try:
            assert await reserve("first", 8)
            assert await reserve("first", 8)
            assert not await reserve("second", 3)
            assert await reserve("third", 2)
            await client.settle_bytes(key, "first", sent=5)
            await client.settle_bytes(key, "first", sent=5)
            assert not await reserve("second", 4)
            assert await reserve("second", 3)
            assert 0 < await client.raw.ttl(key) <= 60
            await client.delete(key)
            assert await reserve("new", 10)
            await client.settle_bytes(key, "second", sent=0)
            assert not await reserve("late", 1)
        finally:
            await client.delete(key)
    finally:
        await client.close()
