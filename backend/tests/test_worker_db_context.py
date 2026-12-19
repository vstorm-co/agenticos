"""The background engine: one pool-less engine for the process, not one per call.

A new engine runs its dialect's first-connect queries again, and a workflow step
opens several sessions, so building one per session paid that on every one.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.pool import NullPool

from app.db import session as db_session

pytestmark = pytest.mark.anyio


async def test_worker_sessions_share_the_process_engine_and_build_none() -> None:
    with patch.object(db_session, "create_async_engine") as make_engine:
        async with db_session.get_worker_db_context() as first:
            pass
        async with db_session.get_worker_db_context() as second:
            pass
        async with db_session.get_independent_db_context() as third:
            pass
    make_engine.assert_not_called()
    for session in (first, second, third):
        assert session.bind is db_session.worker_engine


async def test_worker_connections_come_from_the_process_engine() -> None:
    connection = AsyncMock()
    worker_engine = MagicMock()
    worker_engine.connect.return_value.__aenter__.return_value = connection
    with (
        patch.object(db_session, "create_async_engine") as make_engine,
        patch.object(db_session, "worker_engine", worker_engine),
    ):
        async with db_session.get_worker_connection() as held:
            assert held is connection
    make_engine.assert_not_called()
    worker_engine.connect.return_value.__aexit__.assert_awaited_once()
    worker_engine.dispose.assert_not_called()


def test_the_background_engine_holds_no_connection_between_sessions() -> None:
    # Pool-less is what keeps it usable from any loop and free of waits on a
    # pool its caller already holds (`get_independent_db_context`).
    assert isinstance(db_session.worker_engine.pool, NullPool)
    assert db_session.worker_engine is not db_session.engine


async def test_closing_the_database_disposes_the_background_engine() -> None:
    engines = {
        name: AsyncMock()
        for name in ("engine", "vector_engine", "agent_vector_engine", "worker_engine")
    }
    with patch.multiple(db_session, **engines):
        await db_session.close_db()
    for engine in engines.values():
        engine.dispose.assert_awaited_once()
