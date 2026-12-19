"""A sync log leaves `running` once: a finishing run and a cancel cannot overwrite each other."""

import asyncio
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.exceptions import BadRequestError
from app.db.models.sync_log import SyncLog
from app.services.rag_sync import RAGSyncService

pytestmark = pytest.mark.anyio


async def _log(db, status: str = "running") -> SyncLog:
    log = SyncLog(source="gdrive", collection_name="docs", mode="full", status=status)
    db.add(log)
    await db.flush()
    return log


async def test_a_run_finishing_after_a_cancel_keeps_it_cancelled(db) -> None:
    log = await _log(db)
    runs = RAGSyncService(db)

    await runs.cancel_sync(str(log.id))
    finished = await runs.complete_sync(str(log.id), status="done", ingested=3)
    recorded = await runs.complete_sync(
        str(log.id), status="cancelled", expected_status="cancelled", ingested=1
    )

    assert finished is None
    assert recorded is not None
    await db.refresh(log)
    assert (log.status, log.ingested) == ("cancelled", 1)


async def test_a_cancel_after_the_run_finished_is_refused_and_changes_nothing(db) -> None:
    log = await _log(db)
    runs = RAGSyncService(db)
    await runs.complete_sync(str(log.id), status="done", ingested=2)

    with pytest.raises(BadRequestError):
        await runs.cancel_sync(str(log.id))

    await db.refresh(log)
    assert (log.status, log.ingested) == ("done", 2)


async def test_an_uncancelled_run_completes_as_before(db) -> None:
    log = await _log(db)

    done = await RAGSyncService(db).complete_sync(str(log.id), status="error", failed=1)

    assert done is not None
    await db.refresh(log)
    assert (log.status, log.failed) == ("error", 1)


async def test_a_cancel_from_another_session_waits_for_the_finish_and_is_refused(
    engine: AsyncEngine,
) -> None:
    """The row lock, between two real sessions: the finish holds it, the cancel waits."""
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        log = await _log(db)
        await db.commit()
        log_id = str(log.id)

    async with factory() as finishing, factory() as cancelling:
        assert await RAGSyncService(finishing).complete_sync(log_id, status="done") is not None
        # Waits on `finishing`'s lock, then finds the log no longer running.
        refusal = asyncio.ensure_future(RAGSyncService(cancelling).cancel_sync(log_id))
        await asyncio.sleep(0.2)
        assert not refusal.done()
        await finishing.commit()
        with pytest.raises(BadRequestError):
            await asyncio.wait_for(refusal, 10)
        await cancelling.rollback()

    async with factory() as db:
        settled = await db.get(SyncLog, uuid.UUID(log_id))
        assert settled is not None and settled.status == "done"
