"""What an ingestion job that ended for good leaves behind, settled (Codex on #2248).

A child the memory watchdog stopped never reaches its handler's cleanup, so its
document read `processing` and its sync log `running` with nothing left to
finish them. The worker hands the ending to these.
"""

import uuid
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.worker import handlers
from app.worker.jobs import (
    INGEST_DOCUMENT,
    SYNC_COLLECTION,
    SYNC_SOURCE,
    IngestDocument,
    SyncCollection,
    SyncConnectorSource,
)
from app.worker.tasks import rag_tasks

pytestmark = pytest.mark.anyio

MODULE = "app.worker.tasks.rag_tasks"


@asynccontextmanager
async def _db() -> Any:
    yield MagicMock()


def _document() -> IngestDocument:
    return IngestDocument(
        rag_document_id=uuid.uuid4(),
        collection_name="docs",
        filepath="media/rag/a.pdf",
        source_path="a.pdf",
        replace=False,
        attempt=2,
    )


async def test_a_lost_ingestion_fails_its_document_with_why() -> None:
    job = _document()
    with patch(f"{MODULE}._fail_document", new=AsyncMock()) as fail:
        await handlers.settle_ended(
            INGEST_DOCUMENT.kind, INGEST_DOCUMENT.dump(job), "stopped by the memory watchdog"
        )

    fail.assert_awaited_once_with(
        str(job.rag_document_id),
        error_message="The sync stopped before completion. Review the worker log and source configuration before retrying.",
        attempt=2,
        settling=True,
    )


@pytest.mark.parametrize(("status", "closed"), [("running", True), ("completed", False)])
async def test_a_lost_collection_sync_closes_its_log_only_while_it_runs(
    status: str, closed: bool
) -> None:
    job = SyncCollection(
        sync_log_id=uuid.uuid4(),
        source="local",
        collection_name="docs",
        mode="full",
        path="/d",
        knowledge_base_id=None,
    )
    with (
        patch(f"{MODULE}.get_worker_db_context", _db),
        patch(
            f"{MODULE}.sync_log_repo.get_by_id",
            new=AsyncMock(return_value=MagicMock(status=status)),
        ),
        patch(f"{MODULE}._update_sync_log", new=AsyncMock()) as close,
    ):
        await handlers.settle_ended(SYNC_COLLECTION.kind, SYNC_COLLECTION.dump(job), "killed")

    assert close.await_count == int(closed)
    if closed:
        assert close.await_args.kwargs == {
            "error_message": "The sync stopped before completion. Review the worker log and source configuration before retrying."
        }


async def test_a_lost_collection_sync_whose_log_is_gone_closes_nothing() -> None:
    job = SyncCollection(
        sync_log_id=uuid.uuid4(),
        source="local",
        collection_name="docs",
        mode="full",
        path="/d",
        knowledge_base_id=None,
    )
    with (
        patch(f"{MODULE}.get_worker_db_context", _db),
        patch(f"{MODULE}.sync_log_repo.get_by_id", new=AsyncMock(return_value=None)),
        patch(f"{MODULE}._update_sync_log", new=AsyncMock()) as close,
    ):
        await rag_tasks.settle_lost_collection_sync(job, "killed")

    close.assert_not_awaited()


async def test_a_lost_source_sync_marks_the_source_and_closes_the_log_it_was_queued_with() -> None:
    """Its own log, by id - never the source's newest running one, which can be a
    manual sync queued behind it (Codex, #2248)."""
    log_id = uuid.uuid4()
    target_id = uuid.uuid4()
    job = SyncConnectorSource(source_id=uuid.uuid4(), sync_log_id=log_id)
    sources = MagicMock(update_after_sync=AsyncMock())
    with (
        patch(f"{MODULE}.get_worker_db_context", _db),
        patch(f"{MODULE}.SyncSourceService", return_value=sources),
        patch(
            f"{MODULE}.sync_log_repo.get_by_id",
            new=AsyncMock(return_value=MagicMock(knowledge_base_id=target_id)),
        ),
        patch(f"{MODULE}._close_running_log", new=AsyncMock()) as close,
    ):
        await handlers.settle_ended(SYNC_SOURCE.kind, SYNC_SOURCE.dump(job), "killed")

    sources.update_after_sync.assert_awaited_once_with(
        str(job.source_id),
        "error",
        "The sync stopped before completion. Review the worker log and source configuration before retrying.",
        expected_knowledge_base_id=target_id,
    )
    close.assert_awaited_once_with(str(log_id), "killed")


@pytest.mark.parametrize("log_exists", [False, True])
async def test_a_lost_source_sync_without_a_recorded_target_cannot_settle_source_status(
    log_exists: bool,
) -> None:
    job = SyncConnectorSource(source_id=uuid.uuid4(), sync_log_id=uuid.uuid4())
    sources = MagicMock(update_after_sync=AsyncMock())
    with (
        patch(f"{MODULE}.get_worker_db_context", _db),
        patch(
            f"{MODULE}.sync_log_repo.get_by_id",
            new=AsyncMock(return_value=MagicMock(knowledge_base_id=None) if log_exists else None),
        ),
        patch(f"{MODULE}.SyncSourceService", return_value=sources),
        patch(f"{MODULE}._close_running_log", new=AsyncMock()) as close,
    ):
        await rag_tasks.settle_lost_source_sync(job, "killed")
    sources.update_after_sync.assert_not_awaited()
    close.assert_awaited_once_with(str(job.sync_log_id), "killed")


async def test_a_sync_queued_without_a_log_cannot_infer_the_sources_current_target() -> None:
    """Without a recorded target, old work must not overwrite a newly assigned base."""
    job = SyncConnectorSource(source_id=uuid.uuid4(), sync_log_id=None)
    sources = MagicMock(update_after_sync=AsyncMock())
    with (
        patch(f"{MODULE}.get_worker_db_context", _db),
        patch(f"{MODULE}.SyncSourceService", return_value=sources),
        patch(f"{MODULE}._close_running_log", new=AsyncMock()) as close,
    ):
        await rag_tasks.settle_lost_source_sync(job, "killed")

    close.assert_not_awaited()
    sources.update_after_sync.assert_not_awaited()


async def test_a_kind_that_leaves_nothing_behind_settles_nothing() -> None:
    await handlers.settle_ended("expire-approvals", {}, "dead")


@pytest.mark.parametrize(("attempt", "closed"), [(1, False), (2, True)])
async def test_a_failed_collection_sync_closes_its_log_only_on_the_last_attempt(
    attempt: int, closed: bool
) -> None:
    from app.worker.attempt import Attempt, running

    job = SyncCollection(
        sync_log_id=uuid.uuid4(),
        source="local",
        collection_name="docs",
        mode="full",
        path="/d",
        knowledge_base_id=None,
    )
    with (
        patch(f"{MODULE}._run_sync", new=AsyncMock(side_effect=RuntimeError("disk full"))),
        patch(f"{MODULE}._update_sync_log", new=AsyncMock()) as close,
        running(Attempt(attempt, 2)),
        pytest.raises(RuntimeError),
    ):
        await rag_tasks.sync_collection(job)

    assert close.await_count == int(closed)


async def test_the_run_binds_the_parser_task_store_and_ends_a_docling_refusal() -> None:
    from collections.abc import AsyncIterator
    from pathlib import Path

    from app.db.models.rag_document import DocumentStatus
    from app.services.rag.docling import DoclingRefused
    from app.services.rag.ingestion import IngestionService
    from app.worker.attempt import Attempt, running

    job = _document()
    refusal = "Docling could not read pages 2."
    processor = MagicMock(process_file=AsyncMock(side_effect=DoclingRefused(refusal)))
    build = AsyncMock(return_value=processor)
    documents = MagicMock(
        get_document=AsyncMock(
            return_value=MagicMock(
                organization_id=None,
                ingestion_config={},
                knowledge_base_id=None,
                status=DocumentStatus.PROCESSING,
            )
        )
    )

    @asynccontextmanager
    async def ingestion_service(*, processor: Any, **_: Any) -> AsyncIterator[IngestionService]:
        yield IngestionService(processor=processor, vector_store=MagicMock())

    with (
        patch.object(rag_tasks, "get_worker_db_context", new=_db),
        patch.object(rag_tasks, "_ingestion_service", new=ingestion_service),
        patch.object(rag_tasks.rag_document_repo, "record_ingestion_progress", new=AsyncMock()),
        patch.object(rag_tasks, "_record_embedding_spend", new=AsyncMock()),
        patch.object(rag_tasks, "IngestionConfigService") as config_service,
        patch.object(rag_tasks, "_fail_document", new=AsyncMock()) as fail,
        patch("app.services.rag_document.RAGDocumentService", return_value=documents),
        patch.object(rag_tasks.rag_scratch, "parse_source") as source,
    ):
        config_service.return_value.build_processor = build

        @asynccontextmanager
        async def parse_source(path: Path, **_: Any) -> AsyncIterator[Path]:
            yield path

        source.side_effect = parse_source
        with running(Attempt(number=1, of=2)):
            outcome = await rag_tasks._run_ingestion(
                str(job.rag_document_id), "docs", "media/a.pdf", "a.pdf", False, 2
            )

    store = build.await_args.kwargs["task_store"]
    assert isinstance(store, rag_tasks._DocumentParserTasks)
    assert (store._id, store._attempt) == (str(job.rag_document_id), 2)
    assert outcome["status"] == "refused"
    fail.assert_awaited_once()
    assert fail.await_args.kwargs["final"] is True
    assert fail.await_args.kwargs["error_message"] == refusal


@pytest.mark.parametrize("own_only", [True, False])
async def test_a_retry_hands_the_ingester_its_replace_guard(own_only: bool) -> None:
    """Only a retry narrows the replace: the guard reaches `ingest_file` bound to
    this document and collection, and an ordinary ingest gets none."""
    from collections.abc import AsyncIterator
    from pathlib import Path

    from app.db.models.rag_document import DocumentStatus
    from app.services.rag.models import IngestionResult, IngestionStatus

    job = _document()
    seen: dict[str, Any] = {}

    class Ingester:
        async def ingest_file(self, **kwargs: Any) -> IngestionResult:
            seen.update(kwargs)
            return IngestionResult(
                status=IngestionStatus.ERROR, error_message="stop here", refused=True
            )

    @asynccontextmanager
    async def ingestion_service(**_: Any) -> AsyncIterator[Ingester]:
        yield Ingester()

    @asynccontextmanager
    async def parse_source(path: Path, **_: Any) -> AsyncIterator[Path]:
        yield path

    documents = MagicMock(
        get_document=AsyncMock(
            return_value=MagicMock(
                organization_id=None,
                ingestion_config={},
                knowledge_base_id=None,
                status=DocumentStatus.PROCESSING,
            )
        )
    )
    untracked = AsyncMock(return_value=True)
    with (
        patch.object(rag_tasks, "get_worker_db_context", new=_db),
        patch.object(rag_tasks, "_ingestion_service", new=ingestion_service),
        patch.object(rag_tasks, "_record_embedding_spend", new=AsyncMock()),
        patch.object(rag_tasks, "IngestionConfigService") as config_service,
        patch.object(rag_tasks, "_fail_document", new=AsyncMock()),
        patch.object(rag_tasks, "_untracked_by_others", new=untracked),
        patch("app.services.rag_document.RAGDocumentService", return_value=documents),
        patch.object(rag_tasks.rag_scratch, "parse_source", side_effect=parse_source),
    ):
        config_service.return_value.build_processor = AsyncMock(return_value=MagicMock())
        await rag_tasks._run_ingestion(
            str(job.rag_document_id),
            "docs",
            "media/a.pdf",
            "a.pdf",
            True,
            2,
            replace_own_only=own_only,
        )
        guard = seen["may_replace"]
        if own_only:
            assert await guard("vec-1") is True
            untracked.assert_awaited_once_with("vec-1", str(job.rag_document_id), "docs")
        else:
            assert guard is None
