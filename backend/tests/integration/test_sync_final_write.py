"""A connector sync whose outcome cannot be recorded closes its log, on real sessions.

The final write holds the log's row lock (the compare-and-set). The fallback
that closes the log runs in a second session, and waited on that lock for as
long as the first session stayed open - the job's whole timeout.
"""

import asyncio
import contextlib
import uuid
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db.models.sync_log import SyncLog
from app.services.rag.connectors import RemoteListing
from app.services.sync_source import SyncSourceService
from app.worker.tasks import rag_tasks
from tests.integration.test_paused_sync_source import _kb, _org, _source

pytestmark = pytest.mark.anyio


class _Empty:
    async def remote_version(self, *_: object) -> None:
        return None

    async def list_files(self, *_: object) -> RemoteListing:
        return RemoteListing(files=[])

    async def aclose(self) -> None:
        return None


async def test_a_failed_source_update_closes_the_log_without_hanging(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as db:
        organization = await _org(db)
        kb = _kb(organization.id, uuid.uuid4(), "docs", None)
        db.add(kb)
        await db.flush()
        source = await _source(db, organization, knowledge_base_id=kb.id)
        log = await SyncSourceService(db).trigger_sync(str(source.id))
        await db.commit()
        source_id, log_id = str(source.id), str(log.id)

    @contextlib.asynccontextmanager
    async def worker_db() -> AsyncGenerator[AsyncSession]:
        async with factory() as db:
            yield db
            await db.commit()

    @contextlib.asynccontextmanager
    async def ingester(**_: object) -> AsyncGenerator[MagicMock]:
        yield MagicMock()

    config = MagicMock()
    config.return_value.build_processor = AsyncMock(return_value=MagicMock())
    config.return_value.resolved_image_model = AsyncMock(return_value=None)
    monkeypatch.setattr(rag_tasks, "get_worker_db_context", worker_db)
    monkeypatch.setattr(rag_tasks, "_connector_credential", AsyncMock(return_value=(None, None)))
    monkeypatch.setattr(rag_tasks, "_ingestion_service", ingester)
    monkeypatch.setattr(rag_tasks, "IngestionConfigService", config)
    monkeypatch.setattr(rag_tasks, "assert_organization_within_budget", AsyncMock())
    monkeypatch.setattr(rag_tasks, "_record_embedding_spend", AsyncMock())
    monkeypatch.setitem(rag_tasks.CONNECTOR_REGISTRY, "web", _Empty)
    monkeypatch.setattr(
        rag_tasks.SyncSourceService,
        "update_after_sync",
        AsyncMock(side_effect=RuntimeError("lost the connection")),
    )

    async with asyncio.timeout(10):
        await rag_tasks._sync_source(source_id, log_id)

    async with factory() as db:
        closed = await db.get(SyncLog, uuid.UUID(log_id))
        assert closed is not None
        assert (closed.status, closed.error_message) == ("error", rag_tasks.UNRECORDED_OUTCOME)
