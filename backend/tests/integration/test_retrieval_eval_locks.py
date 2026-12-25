"""Concurrent benchmark runs cannot rebuild a collection another run is measuring."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.db.locks import LockScope, hold_name, hold_name_within
from app.repositories import collection_teardown_repo
from tests.test_retrieval_eval import run

pytestmark = pytest.mark.anyio


@pytest.fixture
async def evaluation_connections(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[None]:
    # Match the harness's dedicated connections: returning a pooled connection
    # would retain a session lock after the context exits.
    dedicated = create_async_engine(engine.url, poolclass=NullPool)

    @asynccontextmanager
    async def connection() -> AsyncGenerator[AsyncConnection]:
        async with dedicated.connect() as current:
            yield current

    monkeypatch.setattr(run, "get_worker_connection", connection)
    try:
        yield
    finally:
        await dedicated.dispose()


async def test_a_collection_remains_reserved_across_commits_until_the_run_exits(
    evaluation_connections: None,
) -> None:
    name = f"eval_{uuid4().hex}"
    async with run.collection_locks([name]):
        with pytest.raises(SystemExit, match="Another retrieval evaluation"):
            async with run.collection_locks([name]):
                pass
        async with run.collection_locks([name + "_other"]):
            pass

    async with run.collection_locks([name]):
        pass


async def test_a_refused_run_releases_any_collections_it_already_reserved(
    evaluation_connections: None,
) -> None:
    prefix = f"eval_{uuid4().hex}"
    async with run.collection_locks([prefix + "_b"]):
        with pytest.raises(SystemExit, match="Another retrieval evaluation"):
            async with run.collection_locks([prefix + "_a", prefix + "_b"]):
                pass
        async with run.collection_locks([prefix + "_a"]):
            pass


@pytest.mark.parametrize("failure", [RuntimeError, asyncio.CancelledError])
async def test_an_interrupted_run_releases_its_collections(
    evaluation_connections: None, failure: type[BaseException]
) -> None:
    name = f"eval_{uuid4().hex}"
    with pytest.raises(failure):
        async with run.collection_locks([name]):
            raise failure()

    async with run.collection_locks([name]):
        pass


async def test_a_run_can_write_to_the_collections_it_reserved(
    evaluation_connections: None, engine: AsyncEngine
) -> None:
    """A write with no base holds the name exclusively, on a connection of its own.

    The run used to hold it too, for as long as it lasted, and its first page waited for ever.
    """
    name = f"eval_{uuid4().hex}"
    async with run.collection_locks([name]), AsyncSession(engine) as db:
        async with asyncio.timeout(5):
            assert await collection_teardown_repo.hold_unreserved(db, name)


async def test_a_held_name_cannot_be_claimed_until_it_is_let_go(
    evaluation_connections: None, engine: AsyncEngine
) -> None:
    name = f"eval_{uuid4().hex}"
    async with AsyncSession(engine) as db:
        async with run.names_held([name]):
            assert not await hold_name_within(db, LockScope.COLLECTION_TEARDOWN, name, wait_ms=25)
            await db.rollback()
        assert await hold_name_within(db, LockScope.COLLECTION_TEARDOWN, name, wait_ms=25)


async def test_a_collection_a_base_has_claimed_is_not_dropped(
    evaluation_connections: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def claimed(_names: list[str]) -> None:
        raise SystemExit("A knowledge base already uses it")

    monkeypatch.setattr(run, "refuse_held_names", claimed)
    store = AsyncMock()
    with pytest.raises(SystemExit, match="already uses"):
        await run.drop_unclaimed(store, f"eval_{uuid4().hex}")
    store.delete_collection.assert_not_awaited()


async def test_an_existing_collection_claim_refuses_an_evaluation_and_releases_its_locks(
    evaluation_connections: None,
    engine: AsyncEngine,
) -> None:
    name = f"eval_{uuid4().hex}"
    async with AsyncSession(engine) as db:
        await hold_name(db, LockScope.COLLECTION_TEARDOWN, name)
        with pytest.raises(SystemExit, match="knowledge-base operation"):
            async with run.names_held([name]):
                pass
        await db.rollback()
    async with run.names_held([name]):
        pass
