"""A settlement that finds its document deleted removes the chunks it wrote (#2565).

The delete purges by the row's vector id, which is `NULL` until the ingest settles,
so each settler is what has to clean up. The orderings against a real delete are
`tests/integration/test_document_delete_mid_ingest.py`.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.dialects import postgresql

from app.db.models.rag_document import DocumentStatus, ParseState, RAGDocument
from app.db.vector_tables import VectorScope
from app.repositories import rag_document_repo
from app.services.rag.ingestion import IngestionService
from app.services.rag.models import (
    Document,
    DocumentMetadata,
    DocumentPageChunk,
    IngestionResult,
    IngestionStatus,
)
from app.services.rag_document import RAGDocumentService
from app.worker.jobs import DISCARD_VECTOR_DOCUMENT, DiscardVectorDocument, IngestDocument
from app.worker.tasks import rag_tasks, teardown_tasks

pytestmark = pytest.mark.anyio

DONE = IngestionResult(status=IngestionStatus.DONE, document_id="vec-1", chunk_count=2)


async def _complete(service: RAGDocumentService) -> bool:
    return await service.complete_ingestion(
        str(uuid.uuid4()),
        vector_document_id="vec-1",
        chunk_count=2,
        replaced_document_id=None,
        warnings=None,
        attempt=1,
    )


class TestCompletingAnIngest:
    async def test_a_row_already_gone_reports_it_rather_than_raising(self, monkeypatch) -> None:
        update = AsyncMock()
        monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=None))
        monkeypatch.setattr(rag_document_repo, "update_status", update)

        assert await _complete(RAGDocumentService(MagicMock(execute=AsyncMock()))) is False
        update.assert_not_awaited()

    async def test_a_row_deleted_before_the_update_reports_it(self, monkeypatch) -> None:
        monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=MagicMock()))
        monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=None))
        monkeypatch.setattr(
            rag_document_repo, "tracks_vector_document", AsyncMock(return_value=False)
        )

        assert await _complete(RAGDocumentService(MagicMock(execute=AsyncMock()))) is False

    @pytest.mark.parametrize("tracked", [False, True])
    async def test_a_superseded_attempt_keeps_only_tracked_chunks(
        self, monkeypatch, tracked: bool
    ) -> None:
        """A retry can take over after the vector commit but before settlement."""
        superseded = AsyncMock()
        present = AsyncMock(return_value=tracked)
        monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=MagicMock()))
        monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=None))
        monkeypatch.setattr(rag_document_repo, "tracks_vector_document", present)
        monkeypatch.setattr(rag_document_repo, "get_superseded", superseded)

        assert await _complete(RAGDocumentService(MagicMock(execute=AsyncMock()))) is tracked
        assert present.await_args.kwargs == {"vector_document_id": "vec-1"}
        superseded.assert_not_awaited()

    @pytest.mark.parametrize("scoped", [False, True])
    async def test_a_settled_row_reports_it_was_recorded(
        self, monkeypatch: pytest.MonkeyPatch, scoped: bool
    ) -> None:
        doc = RAGDocument(
            id=uuid.uuid4(),
            organization_id=uuid.uuid4() if scoped else None,
            knowledge_base_id=uuid.uuid4() if scoped else None,
        )
        monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=doc))
        monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=doc))
        with patch(
            "app.services.eval_suite.EvalSuiteService.dependency_changed", AsyncMock()
        ) as changed:
            assert await _complete(RAGDocumentService(MagicMock(execute=AsyncMock()))) is True

        if scoped:
            changed.assert_awaited_once_with(
                organization_id=doc.organization_id,
                kind="knowledge_base",
                resource_id=doc.knowledge_base_id,
            )
        else:
            changed.assert_not_awaited()


@pytest.mark.parametrize("parsed_path", [None, "rag/a.parsed.jsonl"])
async def test_the_delete_reads_the_vector_id_from_the_deleted_row(parsed_path: str | None) -> None:
    """`RETURNING`, so a settlement committed after the caller loaded the row is seen."""
    result = MagicMock()
    result.all.return_value = [("rag/a.md", parsed_path, "vec-1")]
    order: list[str] = []
    db = MagicMock(flush=AsyncMock())

    async def execute(statement: object) -> MagicMock:
        order.append(str(statement.compile(dialect=postgresql.dialect())))
        return result

    async def picture_paths(*_args: object) -> list[str]:
        order.append("pictures")
        return []

    db.execute = AsyncMock(side_effect=execute)
    doc_id = uuid.uuid4()

    with patch(
        "app.repositories.rag_document.document_picture_repo.storage_paths_where",
        picture_paths,
    ):
        deleted = await rag_document_repo.delete_with_vectors(db, doc_id)

    # Locked before the picture paths are read, so a picture an ingestion keeps
    # meanwhile is either read or refused on its parent's key - never orphaned.
    assert order[0].endswith("FOR UPDATE") and order[1] == "pictures"

    assert deleted.vector_document_ids == ["vec-1"]
    assert deleted.storage_paths == ["rag/a.md", *([parsed_path] if parsed_path else [])]
    sql = str(db.execute.await_args.args[0].compile(dialect=postgresql.dialect()))
    assert sql.startswith("DELETE FROM rag_documents WHERE rag_documents.id =")
    assert (
        "RETURNING rag_documents.storage_path, rag_documents.parsed_content_path, "
        "rag_documents.vector_document_id"
    ) in sql


@pytest.mark.parametrize("found", [True, False])
async def test_vector_ownership_reads_past_the_cached_row(found: bool) -> None:
    """A column select, which the identity map cannot answer from a loaded row."""
    db = MagicMock(scalar=AsyncMock(return_value=uuid.uuid4() if found else None))

    assert (
        await rag_document_repo.tracks_vector_document(db, uuid.uuid4(), vector_document_id="vec-1")
        is found
    )
    sql = str(db.scalar.await_args.args[0].compile(dialect=postgresql.dialect()))
    assert sql.startswith("SELECT rag_documents.id")
    assert "WHERE rag_documents.id =" in sql
    assert "AND rag_documents.vector_document_id =" in sql


@pytest.mark.parametrize("reported", [False, True])
async def test_a_stalled_retry_checks_the_observed_progress_even_when_absent(
    reported: bool,
) -> None:
    from app.core.ingestion_progress import IngestionProgressSnapshot

    snapshot = (
        IngestionProgressSnapshot(
            stage="parsing",
            completed=None,
            total=None,
            milestone_at="",
            dispatch_attempt=1,
            queue_attempt=1,
        )
        if reported
        else None
    )
    db = MagicMock(execute=AsyncMock(return_value=MagicMock(rowcount=0)))
    assert (
        await rag_document_repo.update_status(
            db,
            uuid.uuid4(),
            status=DocumentStatus.PROCESSING,
            expected_attempt=1,
            retrying_stalled=True,
            stalled_progress=snapshot,
        )
        is None
    )

    sql = str(db.execute.await_args.args[0].compile(dialect=postgresql.dialect()))
    where = sql.split("WHERE", 1)[1]
    assert "rag_documents.status =" in where
    assert (
        "rag_documents.ingestion_progress ="
        if reported
        else "rag_documents.ingestion_progress IS NULL"
    ) in where


@pytest.mark.parametrize("unless_parsing", [True, False])
async def test_an_index_claim_may_also_refuse_a_row_a_preview_holds(unless_parsing: bool) -> None:
    result = MagicMock(rowcount=0)
    db = MagicMock(execute=AsyncMock(return_value=result))

    claimed = await rag_document_repo.update_status(
        db,
        uuid.uuid4(),
        status=DocumentStatus.PROCESSING,
        expected_attempt=1,
        unless_parsing=unless_parsing,
    )

    assert claimed is None
    sql = str(db.execute.await_args.args[0].compile(dialect=postgresql.dialect()))
    assert ("rag_documents.parse_state !=" in sql) is unless_parsing


@pytest.mark.parametrize(
    ("state", "parsing"), [(ParseState.PARSING, True), (ParseState.PARSED, False), (None, False)]
)
async def test_parsing_is_read_from_the_row_not_the_session(
    state: ParseState | None, parsing: bool
) -> None:
    db = MagicMock(scalar=AsyncMock(return_value=state))

    assert await rag_document_repo.is_parsing(db, uuid.uuid4()) is parsing
    sql = str(db.scalar.await_args.args[0].compile(dialect=postgresql.dialect()))
    assert sql.startswith("SELECT rag_documents.parse_state")


@asynccontextmanager
async def _session() -> AsyncIterator[MagicMock]:
    yield MagicMock()


SCOPE = VectorScope(tenant=uuid.uuid4(), knowledge_base_id=uuid.uuid4())


class TestQueueingTheRemoval:
    async def test_the_job_carries_the_scope_the_chunks_were_stamped_with(
        self, monkeypatch
    ) -> None:
        """A job, in the settlement's transaction: the row is gone, so a removal
        that could only log its failure would leave the chunks searchable for good."""
        queued = AsyncMock()
        monkeypatch.setattr("app.services.rag_document.enqueue", queued)
        db = MagicMock()

        await RAGDocumentService(db).discard_untracked("docs", "vec-1", scope=SCOPE)

        assert queued.await_args.args[:2] == (db, DISCARD_VECTOR_DOCUMENT)
        assert queued.await_args.args[2] == DiscardVectorDocument(
            collection="docs",
            vector_document_id="vec-1",
            tenant=SCOPE.tenant,
            knowledge_base_id=SCOPE.knowledge_base_id,
        )

    @pytest.mark.security
    async def test_the_job_deletes_only_within_that_scope(self, monkeypatch) -> None:
        store = MagicMock(delete_document=AsyncMock())

        @asynccontextmanager
        async def vector_store() -> AsyncIterator[MagicMock]:
            yield store

        monkeypatch.setattr(teardown_tasks, "_vector_store", vector_store)

        await teardown_tasks.discard_vector_document(
            DiscardVectorDocument(
                collection="docs",
                vector_document_id="vec-1",
                tenant=SCOPE.tenant,
                knowledge_base_id=SCOPE.knowledge_base_id,
            )
        )

        store.delete_document.assert_awaited_once_with(
            "docs",
            "vec-1",
            VectorScope(tenant=SCOPE.tenant, knowledge_base_id=SCOPE.knowledge_base_id),
        )

    def test_the_worker_runs_it(self) -> None:
        from app.worker.handlers import production

        assert DISCARD_VECTOR_DOCUMENT.kind in production()


def _documents(*, recorded: bool) -> MagicMock:
    return MagicMock(
        complete_ingestion=AsyncMock(return_value=recorded),
        discard_untracked=AsyncMock(),
        add_claims=AsyncMock(),
    )


@asynccontextmanager
async def _session() -> AsyncIterator[MagicMock]:
    yield MagicMock()


class TestASyncSettlingADeletedRow:
    async def test_it_queues_the_removal_under_the_ingesters_scope(self) -> None:
        documents = _documents(recorded=False)

        with (
            patch.object(rag_tasks, "get_worker_db_context", new=_session),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
        ):
            settled = await rag_tasks._settle_document_row(
                str(uuid.uuid4()),
                DONE,
                ingester=MagicMock(scope=SCOPE),
                collection_name="docs",
                inherited=frozenset({uuid.uuid4()}),
            )

        # The sync then counts it as neither ingested nor failed.
        assert settled is False

        documents.discard_untracked.assert_awaited_once_with("docs", "vec-1", scope=SCOPE)
        # Nothing to claim: the row is gone.
        documents.add_claims.assert_not_awaited()

    async def test_a_recorded_row_keeps_its_chunks(self) -> None:
        documents = _documents(recorded=True)

        with (
            patch.object(rag_tasks, "get_worker_db_context", new=_session),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
        ):
            settled = await rag_tasks._settle_document_row(
                str(uuid.uuid4()), DONE, ingester=MagicMock(scope=SCOPE), collection_name="docs"
            )

        assert settled is True
        documents.discard_untracked.assert_not_awaited()


@pytest.fixture
def worker() -> Any:
    """`ingest_document` with an ingest that wrote `vec-1`."""
    documents = _documents(recorded=False)
    documents.get_document = AsyncMock(
        return_value=MagicMock(organization_id=None, ingestion_config={}, knowledge_base_id=None)
    )
    documents.fail_ingestion = AsyncMock()

    @asynccontextmanager
    async def ingestion_service(**_: object) -> AsyncIterator[MagicMock]:
        yield MagicMock(ingest_file=AsyncMock(return_value=DONE))

    with (
        patch.object(rag_tasks, "get_worker_db_context", new=_session),
        patch.object(rag_tasks, "_ingestion_service", new=ingestion_service),
        patch.object(rag_tasks, "_record_embedding_spend", new=AsyncMock()),
        patch.object(rag_tasks, "IngestionConfigService") as config_service,
        patch("app.services.rag_document.RAGDocumentService", return_value=documents),
    ):
        config_service.return_value.build_processor = AsyncMock(return_value=MagicMock())
        yield documents


def _job() -> IngestDocument:
    return IngestDocument(
        rag_document_id=uuid.uuid4(),
        collection_name="docs",
        filepath="queued/a.md",
        source_path="a.md",
        replace=False,
        attempt=1,
    )


class TestAnUploadDeletedWhileItIndexed:
    async def test_its_removal_is_queued_and_the_job_ends(self, worker: MagicMock) -> None:
        outcome = await rag_tasks.ingest_document(_job())

        assert outcome == {"status": "deleted", "filename": "a.md"}
        # The row has no base, so the chunks were written deployment-wide.
        worker.discard_untracked.assert_awaited_once_with(
            "docs", "vec-1", scope=VectorScope(tenant=None)
        )
        # No failure is recorded on a row that is not there, and nothing is raised
        # into a retry that could only fail again.
        worker.fail_ingestion.assert_not_awaited()

    async def test_a_recorded_upload_removes_nothing(self, worker: MagicMock) -> None:
        worker.complete_ingestion = AsyncMock(return_value=True)

        outcome = await rag_tasks.ingest_document(_job())

        assert outcome["status"] == "done"
        worker.discard_untracked.assert_not_awaited()


@pytest.mark.parametrize("recorded", [True, False], ids=["recorded", "deleted"])
async def test_the_cli_queues_the_removal_for_a_row_deleted_meanwhile(
    monkeypatch, tmp_path, recorded: bool
) -> None:
    """Under the command's own scope, and never counted as ingested."""
    from app.commands import rag as rag_command

    (tmp_path / "handbook.md").write_text("body")
    documents = _documents(recorded=recorded)
    documents.create_document = AsyncMock(return_value=MagicMock(id=uuid.uuid4()))
    documents.hold_ingestion_name = AsyncMock()
    documents.fail_ingestion = AsyncMock()
    ingestion = MagicMock(
        scope=VectorScope(tenant=None),
        existing_document=AsyncMock(return_value=MagicMock(document_id=None, content_hash=None)),
        ingest_file=AsyncMock(
            return_value=MagicMock(
                status=MagicMock(value="done"),
                document_id="vec-1",
                chunk_count=2,
                replaced_document_id=None,
                message="Successfully ingested 'handbook.md'",
                error_message=None,
            )
        ),
    )

    @asynccontextmanager
    async def _db() -> AsyncIterator[MagicMock]:
        yield MagicMock()

    complete_sync = AsyncMock()
    monkeypatch.setattr(rag_command, "get_db_context", _db)
    monkeypatch.setattr(rag_command, "RAGDocumentService", lambda _db: documents)
    monkeypatch.setattr(
        rag_command,
        "RAGSyncService",
        lambda _db: MagicMock(
            create_sync_log=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
            complete_sync=complete_sync,
        ),
    )

    await rag_command.ingest_path_async(
        path=str(tmp_path),
        collection="docs",
        recursive=True,
        vector_store=MagicMock(create_collection=AsyncMock()),
        processor=MagicMock(),
        ingestion=ingestion,
    )

    if recorded:
        documents.discard_untracked.assert_not_awaited()
    else:
        documents.discard_untracked.assert_awaited_once_with(
            "docs", "vec-1", scope=VectorScope(tenant=None)
        )
    assert complete_sync.await_args.kwargs["ingested"] == (1 if recorded else 0)
    assert complete_sync.await_args.kwargs["failed"] == 0


class TestAReplacementRetiresTheOldIndexOnlyWhenItSettles:
    """A stalled retry can take the row between the vector write and settlement."""

    @pytest.mark.parametrize("defer", [True, False])
    async def test_the_ingester_leaves_the_replaced_document_for_the_settlement(
        self, defer: bool
    ) -> None:
        document = Document(
            pages=[], metadata=DocumentMetadata(filename="a.md", filesize=1, filetype="md")
        )
        document.chunked_pages = [
            DocumentPageChunk(chunk_content="c", chunk_num=0, page_num=1, content="c")
        ]
        order: list[str] = []
        store = MagicMock(
            insert_document=AsyncMock(side_effect=lambda **_: order.append("insert")),
            delete_document=AsyncMock(side_effect=lambda *_a, **_k: order.append("delete")),
        )
        service = IngestionService(
            processor=MagicMock(process_file=AsyncMock(return_value=document)),
            vector_store=store,
        )
        service.existing_document = AsyncMock(  # type: ignore[method-assign]
            return_value=SimpleNamespace(document_id="old")
        )

        result = await service.ingest_file(
            filepath=Path("a.md"), collection_name="docs", replace=True, defer_replace=defer
        )

        assert result.status is IngestionStatus.DONE
        assert result.replaced_document_id == "old"
        assert order == (["insert"] if defer else ["insert", "delete"])

    async def test_a_superseded_settlement_keeps_the_old_index(self, monkeypatch) -> None:
        monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=MagicMock()))
        monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=None))
        monkeypatch.setattr(
            rag_document_repo, "tracks_vector_document", AsyncMock(return_value=False)
        )
        service = RAGDocumentService(MagicMock(execute=AsyncMock()))
        discard = AsyncMock()
        monkeypatch.setattr(service, "discard_untracked", discard)

        recorded = await service.complete_ingestion(
            str(uuid.uuid4()),
            vector_document_id="vec-1",
            chunk_count=2,
            replaced_document_id="old",
            warnings=None,
            attempt=1,
            discard_replaced=SCOPE,
        )

        assert recorded is False
        discard.assert_not_awaited()

    async def test_the_current_settlement_queues_the_old_index_for_removal(
        self, monkeypatch
    ) -> None:
        doc = RAGDocument(id=uuid.uuid4(), collection_name="docs")
        monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=doc))
        monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=doc))
        monkeypatch.setattr(
            "app.services.rag_document.rag_document_group_repo.inherit_place",
            AsyncMock(return_value=False),
        )
        service = RAGDocumentService(MagicMock(execute=AsyncMock()))
        discard = AsyncMock()
        monkeypatch.setattr(service, "discard_untracked", discard)
        monkeypatch.setattr(service, "_retire_superseded", AsyncMock())
        monkeypatch.setattr(service, "_content_changed", AsyncMock())

        recorded = await service.complete_ingestion(
            str(doc.id),
            vector_document_id="vec-1",
            chunk_count=2,
            replaced_document_id="old",
            warnings=None,
            attempt=1,
            discard_replaced=SCOPE,
        )

        assert recorded is True
        discard.assert_awaited_once_with("docs", "old", scope=SCOPE)

    async def test_a_superseded_upload_discards_only_its_own_vectors(
        self, worker: MagicMock
    ) -> None:
        replaced = IngestionResult(
            status=IngestionStatus.DONE,
            document_id="vec-1",
            chunk_count=2,
            replaced_document_id="old",
        )
        ingest = AsyncMock(return_value=replaced)

        @asynccontextmanager
        async def ingestion_service(**_: object) -> AsyncIterator[MagicMock]:
            yield MagicMock(ingest_file=ingest)

        with patch.object(rag_tasks, "_ingestion_service", new=ingestion_service):
            outcome = await rag_tasks.ingest_document(_job())

        assert outcome == {"status": "deleted", "filename": "a.md"}
        assert ingest.await_args.kwargs["defer_replace"] is True
        settle = worker.complete_ingestion.await_args.kwargs
        assert settle["replaced_document_id"] == "old"
        assert settle["discard_replaced"] == VectorScope(tenant=None)
        worker.discard_untracked.assert_awaited_once_with(
            "docs", "vec-1", scope=VectorScope(tenant=None)
        )
