"""The request and vector pools replace connections closed while idle."""

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db import session as db_session

pytestmark = pytest.mark.anyio


@pytest.mark.usefixtures("database_url")
@pytest.mark.parametrize(
    "pooled_engine", [db_session.engine, db_session.vector_engine], ids=["request", "vector"]
)
async def test_checkout_replaces_a_closed_idle_connection(
    pooled_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Keep the production pool options and isolate connections from other event loops.
    monkeypatch.setattr(pooled_engine.sync_engine, "pool", pooled_engine.pool.recreate())
    try:
        async with pooled_engine.connect() as conn:
            assert await conn.scalar(text("SELECT 1")) == 1
            driver = (await conn.get_raw_connection()).driver_connection
            assert isinstance(driver, asyncpg.Connection)

        driver.terminate()
        assert driver.is_closed()

        async with pooled_engine.connect() as conn:
            assert await conn.scalar(text("SELECT 1")) == 1
            assert (await conn.get_raw_connection()).driver_connection is not driver
    finally:
        await pooled_engine.dispose()
