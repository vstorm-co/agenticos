"""A chunk write checks its knowledge base in the transaction that inserts it (#2561).

The lock itself, against a real delete, is `TestAnIngestRacingItsBasesDelete` in
`tests/integration/test_deletion_reconciliation.py`.
"""

import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql

from app.core.exceptions import NotFoundError
from app.db.models.rag_document import DocumentStatus
from app.db.vector_tables import VectorScope, VectorWriterKind
from app.repositories import collection_teardown_repo, knowledge_base_repo, rag_document_repo
from app.services.rag.ingestion import IngestionService
from app.services.rag.models import (
    Document,
    DocumentMetadata,
    DocumentPage,
    DocumentPageChunk,
    IngestionResult,
    IngestionStatus,
)
from app.services.rag.vectorstore import KnowledgeBaseRemovedError, PgVectorStore
from app.worker.attempt import Attempt, running
from app.worker.jobs import IngestDocument
from app.worker.tasks import rag_tasks

pytestmark = pytest.mark.anyio

BASE = uuid4()


def _document() -> Document:
    document = Document(
        pages=[DocumentPage(page_num=1, content="body")],
        metadata=DocumentMetadata(filename="a.md", filesize=1, filetype="md"),
    )
    document.chunked_pages = [
        DocumentPageChunk(
            chunk_content="body", chunk_num=0, page_num=1, content="body", parent_doc_id=document.id
        )
    ]
    return document


class _Session:
    """Records each statement it runs, and each base held on it."""

    def __init__(self) -> None:
        self.statements: list[str] = []
        self.commits = 0
        self.previous: object | None = MagicMock(doc_date="2026-01-02")

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def execute(self, statement: object, params: object = None) -> MagicMock:
        self.statements.append(str(statement))
        return MagicMock(first=MagicMock(return_value=self.previous))

    async def commit(self) -> None:
        self.commits += 1


def _store(session: _Session) -> PgVectorStore:
    store = PgVectorStore.__new__(PgVectorStore)
    store.async_session = lambda: session  # ty: ignore[invalid-assignment]
    embedder = MagicMock(embed_document=lambda doc: [[0.0] * 3] * len(doc.chunked_pages))
    store._ensure_collection = AsyncMock()  # ty: ignore[invalid-assignment]
    store._for_collection = AsyncMock(return_value=(embedder, 3))  # ty: ignore[invalid-assignment]
    return store


@pytest.fixture
def base_exists(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """The base's answer to the hold, which the hold records on the session it got."""
    answer = {"exists": True}

    async def hold(session: _Session, kb_id: object) -> bool:
        session.statements.append(f"hold {kb_id}")
        return answer["exists"]

    monkeypatch.setattr(knowledge_base_repo, "hold_key_share", hold)
    return answer


@pytest.mark.parametrize("found", [True, False])
async def test_the_hold_is_a_key_share_that_reports_the_base(found: bool) -> None:
    """`FOR KEY SHARE`, which two writes into one base both take without waiting;
    `with_for_update(key_share=True)` alone renders the self-conflicting
    `FOR NO KEY UPDATE`."""
    result = MagicMock()
    result.first.return_value = (BASE,) if found else None
    db = MagicMock(execute=AsyncMock(return_value=result))

    assert await knowledge_base_repo.hold_key_share(db, BASE) is found

    sql = str(db.execute.await_args.args[0].compile(dialect=postgresql.dialect()))
    assert sql.endswith("FOR KEY SHARE")
    assert "knowledge_bases.id =" in sql


class TestTheWriteHoldsItsBase:
    @pytest.mark.security
    @pytest.mark.parametrize("present", [True, False])
    async def test_a_tracked_write_checks_its_row_in_the_chunk_transaction(
        self, base_exists: dict[str, bool], monkeypatch: pytest.MonkeyPatch, present: bool
    ) -> None:
        session = _Session()
        document = _document()
        row_id = uuid4()
        document.metadata.rag_document_id = row_id
        hold = AsyncMock(return_value=VectorWriterKind.DOCUMENT if present else None)
        monkeypatch.setattr(rag_document_repo, "hold_for_vector_write", hold)
        if present:
            await _store(session).insert_document(
                "docs", document, VectorScope(tenant=None, knowledge_base_id=BASE)
            )
            assert session.commits == 1
        else:
            with pytest.raises(KnowledgeBaseRemovedError, match="cleared"):
                await _store(session).insert_document(
                    "docs", document, VectorScope(tenant=None, knowledge_base_id=BASE)
                )
            assert session.statements == [f"hold {BASE}"]
            assert session.commits == 0
        hold.assert_awaited_once_with(
            session,
            row_id,
            collection="docs",
            knowledge_base_id=BASE,
            refresh=None,
            expected_attempt=None,
        )

    async def test_the_base_is_held_in_the_inserts_own_transaction(
        self, base_exists: dict[str, bool]
    ) -> None:
        session = _Session()

        await _store(session).insert_document(
            "docs", _document(), VectorScope(tenant=None, knowledge_base_id=BASE)
        )

        hold, insert = session.statements
        assert hold == f"hold {BASE}"
        assert insert.lstrip().startswith("INSERT INTO")
        assert session.commits == 1

    async def test_a_deleted_base_gets_no_chunks(self, base_exists: dict[str, bool]) -> None:
        base_exists["exists"] = False
        session = _Session()

        store = _store(session)
        with (
            patch.object(store, "_ensure_collection", new_callable=AsyncMock) as ensure,
            pytest.raises(KnowledgeBaseRemovedError) as raised,
        ):
            await store.insert_document(
                "docs", _document(), VectorScope(tenant=None, knowledge_base_id=BASE)
            )
        ensure.assert_not_awaited()
        assert raised.value.details == {"collection": "docs", "knowledge_base_id": str(BASE)}
        assert session.statements == [f"hold {BASE}"]
        assert session.commits == 0

    @pytest.mark.security
    async def test_a_scope_with_no_base_holds_the_name_in_the_inserts_transaction(
        self, base_exists: dict[str, bool], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The CLI and a collection no base claims: there is no base row to hold, so
        a last holder's teardown waits on the name instead (#2747)."""
        session = _Session()
        hold = AsyncMock(return_value=True)
        monkeypatch.setattr(collection_teardown_repo, "hold_unreserved", hold)

        await _store(session).insert_document("docs", _document(), VectorScope(tenant=None))

        hold.assert_awaited_once_with(session, "docs")
        (insert,) = session.statements
        assert insert.lstrip().startswith("INSERT INTO")
        assert session.commits == 1

    @pytest.mark.security
    async def test_a_tracked_unfiled_write_takes_the_name_before_its_row(
        self, base_exists: dict[str, bool], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A teardown takes the name and then locks the rows, so the other order
        ends in `deadlock detected` against `mark_unindexed` (#2747)."""
        order: list[str] = []

        async def hold_name(*_: object) -> bool:
            order.append("name")
            return True

        async def hold_row(*_: object, **__: object) -> bool:
            order.append("row")
            return True

        monkeypatch.setattr(collection_teardown_repo, "hold_unreserved", hold_name)
        monkeypatch.setattr(rag_document_repo, "hold_for_vector_write", hold_row)
        document = _document()
        document.metadata.rag_document_id = uuid4()

        await _store(_Session()).insert_document("docs", document, VectorScope(tenant=None))

        assert order == ["name", "row"]

    @pytest.mark.security
    async def test_a_name_going_away_gets_no_unfiled_chunks(
        self, base_exists: dict[str, bool], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        session = _Session()
        monkeypatch.setattr(
            collection_teardown_repo, "hold_unreserved", AsyncMock(return_value=False)
        )

        store = _store(session)
        with (
            patch.object(store, "_ensure_collection", new_callable=AsyncMock) as ensure,
            pytest.raises(KnowledgeBaseRemovedError) as raised,
        ):
            await store.insert_document("docs", _document(), VectorScope(tenant=None))

        ensure.assert_not_awaited()
        assert raised.value.details == {"collection": "docs"}
        assert session.statements == []
        assert session.commits == 0

    async def test_a_filed_write_does_not_hold_the_name(
        self, base_exists: dict[str, bool], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Its base row serializes it, and ingests into a base do not queue."""
        hold = AsyncMock()
        monkeypatch.setattr(collection_teardown_repo, "hold_unreserved", hold)

        await _store(_Session()).insert_document(
            "docs", _document(), VectorScope(tenant=None, knowledge_base_id=BASE)
        )

        hold.assert_not_awaited()


class TestTheIngesterReportsTheRemovedBase:
    async def test_a_removed_base_is_an_index_failure_with_no_event(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An expected end of the race, so it is logged without the traceback the
        catch-all below it writes for an indexing that broke."""
        store = MagicMock(
            find_existing_document=AsyncMock(return_value=None),
            insert_document=AsyncMock(
                side_effect=KnowledgeBaseRemovedError(
                    message="gone", details={"collection": "docs"}
                )
            ),
        )
        on_event = AsyncMock()
        processor = MagicMock(process_file=AsyncMock(return_value=_document()))
        ingester = IngestionService(processor, store, on_event=on_event)

        with caplog.at_level(logging.INFO, logger="app.services.rag.ingestion"):
            result = await ingester.ingest_file(Path("a.md"), "docs", replace=False)

        assert result.status is IngestionStatus.ERROR
        assert result.error_message == "gone"
        on_event.assert_not_awaited()
        assert [r.levelno for r in caplog.records] == [logging.INFO]
        assert caplog.records[0].exc_info is None


def _ingester(store: MagicMock) -> IngestionService:
    processor = MagicMock(process_file=AsyncMock(return_value=_document()))
    return IngestionService(processor, store)


class TestTheIngesterMarksARefusal:
    """A write skipped on purpose is `refused`, so the worker can end it rather
    than retry it (RR3-c1a)."""

    async def test_a_removed_base_is_a_refusal(self) -> None:
        store = MagicMock(
            find_existing_document=AsyncMock(return_value=None),
            insert_document=AsyncMock(
                side_effect=KnowledgeBaseRemovedError(message="gone", details={})
            ),
        )

        result = await _ingester(store).ingest_file(Path("a.md"), "docs", replace=False)

        assert result.refused is True

    async def test_a_collection_torn_down_is_a_refusal_with_a_written_reason(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        store = MagicMock(find_existing_document=AsyncMock(return_value=None))

        with caplog.at_level(logging.INFO, logger="app.services.rag.ingestion"):
            result = await _ingester(store).ingest_file(
                Path("a.md"), "docs", replace=False, still_wanted=AsyncMock(return_value=False)
            )

        assert result.status is IngestionStatus.ERROR
        assert result.refused is True
        assert result.error_message == "The collection was removed while this file was parsed"
        store.insert_document.assert_not_called()
        assert all(r.exc_info is None for r in caplog.records)

    async def test_an_index_that_broke_is_not_a_refusal(self) -> None:
        store = MagicMock(
            find_existing_document=AsyncMock(return_value=None),
            insert_document=AsyncMock(side_effect=RuntimeError("provider refused")),
        )

        result = await _ingester(store).ingest_file(Path("a.md"), "docs", replace=False)

        assert result.status is IngestionStatus.ERROR
        assert result.refused is False


REFUSAL = "The knowledge base was deleted while this file was being indexed"


@asynccontextmanager
async def _session() -> AsyncIterator[MagicMock]:
    yield MagicMock()


@pytest.fixture
def worker() -> Iterator[dict[str, Any]]:
    """`ingest_document` up to `ingest_file`, which answers what the test sets."""
    answer: dict[str, Any] = {}
    documents = MagicMock(
        get_document=AsyncMock(
            return_value=MagicMock(
                organization_id=None,
                ingestion_config={},
                knowledge_base_id=None,
                status=DocumentStatus.PROCESSING,
            )
        ),
        fail_ingestion=AsyncMock(),
    )
    ingester = MagicMock(ingest_file=AsyncMock(side_effect=lambda **_: answer["result"]))

    @asynccontextmanager
    async def ingestion_service(**_: object) -> AsyncIterator[MagicMock]:
        yield ingester

    with (
        patch.object(rag_tasks, "get_worker_db_context", new=_session),
        patch.object(rag_tasks, "_ingestion_service", new=ingestion_service),
        patch.object(rag_tasks, "_record_embedding_spend", new=AsyncMock()),
        # The row is a stub, so the dispatch reads as still current.
        patch.object(rag_tasks, "_dispatch_ended", new=AsyncMock(return_value=False)),
        patch.object(rag_tasks, "IngestionConfigService") as config_service,
        patch("app.services.rag_document.RAGDocumentService", return_value=documents),
    ):
        config_service.return_value.build_processor = AsyncMock(return_value=MagicMock())
        answer["documents"] = documents
        answer["processor"] = config_service.return_value.build_processor.return_value
        answer["ingester"] = ingester
        yield answer


def _job() -> IngestDocument:
    return IngestDocument(
        rag_document_id=uuid4(),
        collection_name="docs",
        filepath="media/_rag_tmp/a-1.md",
        source_path="a.md",
        replace=False,
        attempt=1,
    )


@pytest.mark.parametrize("stale", [False, True])
async def test_worker_retries_only_the_claimed_picture_attempt(
    worker: dict[str, Any], stale: bool
) -> None:
    job = _job().model_copy(update={"retry_pictures": True, "replace": True})
    record = worker["documents"].get_document.return_value
    record.ingestion_attempt = 2 if stale else 1
    record.ingestion_warnings = {"image_description": {"failed": 1, "total": 8}}
    record.vector_document_id = "published"
    worker["result"] = IngestionResult(
        status=IngestionStatus.ERROR, error_message=REFUSAL, refused=True
    )

    outcome = await rag_tasks.ingest_document(job)
    ingest = worker["ingester"].ingest_file
    if stale:
        assert outcome["status"] == "ended"
        ingest.assert_not_awaited()
        worker["documents"].fail_ingestion.assert_not_awaited()
    else:
        retry = ingest.await_args.kwargs["picture_retry"]
        assert (retry.vector_id, retry.attempt) == ("published", 1)
        assert retry.previous == worker["processor"].retry_failures
        assert (retry.previous.failed, retry.previous.total) == (1, 8)
        assert outcome["status"] == "refused"


class TestTheWorkerEndsARefusal:
    """A refused upload is terminal: the row fails with the written reason on the
    first attempt, the job returns rather than raising into a retry, and the log
    has a line at INFO, not a traceback (RR3-c1a)."""

    async def test_a_refusal_fails_the_row_and_is_not_retried(
        self, worker: dict[str, Any], caplog: pytest.LogCaptureFixture
    ) -> None:
        worker["result"] = IngestionResult(
            status=IngestionStatus.ERROR, error_message=REFUSAL, refused=True
        )

        with (
            running(Attempt(number=1, of=2)),
            caplog.at_level(logging.INFO, logger="app.worker.tasks.rag_tasks"),
        ):
            outcome = await rag_tasks.ingest_document(_job())

        assert outcome["status"] == "refused"
        worker["documents"].fail_ingestion.assert_awaited_once()
        assert worker["documents"].fail_ingestion.await_args.kwargs["error_message"] == REFUSAL
        assert all(r.exc_info is None for r in caplog.records)
        assert max(r.levelno for r in caplog.records) == logging.INFO

    async def test_a_refusal_for_a_row_already_gone_records_nothing_quietly(
        self, worker: dict[str, Any], caplog: pytest.LogCaptureFixture
    ) -> None:
        """A collection drop deletes the rows it tears down, so the row a
        `still_wanted` refusal would fail is usually gone."""
        worker["result"] = IngestionResult(
            status=IngestionStatus.ERROR, error_message=REFUSAL, refused=True
        )
        record = await worker["documents"].get_document()
        worker["documents"].get_document = AsyncMock(
            side_effect=[record, NotFoundError(message="Document not found")]
        )

        with caplog.at_level(logging.INFO, logger="app.worker.tasks.rag_tasks"):
            outcome = await rag_tasks.ingest_document(_job())

        assert outcome["status"] == "refused"
        worker["documents"].fail_ingestion.assert_not_awaited()
        assert max(r.levelno for r in caplog.records) == logging.INFO

    async def test_a_failure_that_is_not_a_refusal_is_still_retried(
        self, worker: dict[str, Any]
    ) -> None:
        worker["result"] = IngestionResult(status=IngestionStatus.ERROR, error_message="broke")

        with running(Attempt(number=1, of=2)), pytest.raises(RuntimeError):
            await rag_tasks.ingest_document(_job())

        worker["documents"].fail_ingestion.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize("found", [True, False])
@pytest.mark.parametrize("attempt", [None, 2])
async def test_the_tracking_row_hold_is_scoped_to_the_current_write(
    found: bool, attempt: int | None
) -> None:
    row_id = uuid4()
    result = MagicMock()
    result.scalar_one_or_none.return_value = VectorWriterKind.DOCUMENT if found else None
    db = MagicMock(execute=AsyncMock(return_value=result))
    assert await rag_document_repo.hold_for_vector_write(
        db, row_id, collection="docs", knowledge_base_id=BASE, expected_attempt=attempt
    ) == (VectorWriterKind.DOCUMENT if found else None)
    statement = db.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    # Only a row still being ingested takes chunks: a last holder's teardown fails
    # another tenant's rows under the name, and a write that reaches its hold after
    # that commits is refused rather than recreating the dropped table (#2568).
    claim: set[object] = {row_id, "docs", BASE, DocumentStatus.PROCESSING}
    if attempt is not None:
        assert str(statement).endswith("FOR SHARE")
        assert "rag_documents.ingestion_attempt =" in str(statement)
        claim.add(attempt)
    else:
        assert str(statement).endswith("FOR KEY SHARE")
    assert set(statement.params.values()) == claim


@pytest.mark.security
async def test_marking_rows_unindexed_waits_for_writes_and_supersedes_their_attempt() -> None:
    """The teardown locks every unfiled row left under the name `FOR UPDATE`, which
    waits out a chunk write holding one `FOR KEY SHARE`, clears the index metadata
    of all of them - one already failed included - and bumps the attempt of those
    not already failed, so a settlement of the attempt in flight is stale and
    cannot mark the row done (#2568)."""
    db = MagicMock(execute=AsyncMock(), flush=AsyncMock())

    await rag_document_repo.mark_unindexed(db, "docs")

    locked, updated = (
        call.args[0].compile(dialect=postgresql.dialect()) for call in db.execute.await_args_list
    )
    assert str(locked).endswith("FOR UPDATE")
    assert "rag_documents.knowledge_base_id IS NULL" in str(locked)
    assert "rag_documents.status" not in str(locked)
    assert "ingestion_attempt=CASE WHEN (rag_documents.status != " in str(updated)
    assert "chunk_count=" in str(updated)
    assert "vector_document_id=" in str(updated)
    assert DocumentStatus.ERROR in updated.params.values()


@pytest.mark.security
async def test_a_clear_with_no_vector_table_has_no_unsettled_vectors() -> None:
    from app.db.models.knowledge_base import KnowledgeBase

    db = MagicMock(scalar=AsyncMock(return_value=None), scalars=AsyncMock())
    kb = KnowledgeBase(id=BASE, collection_name="docs")
    assert await rag_document_repo.stored_vector_ids_at_clear(db, kb) == []
    db.scalars.assert_not_awaited()


class TestASyncSettlesARowItsBaseTookWithIt:
    """A source sync opens its row before the ingest; a base deleted meanwhile
    deletes the row too. Settling it raised `NotFoundError`, and the per-file
    loop's handler settled it again from inside `except`, so the second one
    escaped the loop and failed the whole run with a traceback."""

    @pytest.mark.parametrize(
        "result",
        [
            IngestionResult(status=IngestionStatus.ERROR, error_message=REFUSAL, refused=True),
            IngestionResult(status=IngestionStatus.DONE, document_id="vec-1", chunk_count=1),
        ],
        ids=["refused", "done"],
    )
    async def test_a_row_already_gone_is_noted_and_not_raised(
        self, result: IngestionResult, caplog: pytest.LogCaptureFixture
    ) -> None:
        gone = NotFoundError(message="Document not found")
        documents = MagicMock(
            fail_ingestion=AsyncMock(side_effect=gone),
            # A completion reports a row gone rather than raising (#2565).
            complete_ingestion=AsyncMock(return_value=False),
            discard_untracked=AsyncMock(),
        )
        ingester = MagicMock()

        with (
            patch.object(rag_tasks, "get_worker_db_context", new=_session),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
            caplog.at_level(logging.INFO, logger="app.worker.tasks.rag_tasks"),
        ):
            settled = await rag_tasks._settle_document_row(
                str(uuid4()), result, ingester=ingester, collection_name="docs"
            )

        assert settled is False
        assert max(r.levelno for r in caplog.records) == logging.INFO
        assert all(r.exc_info is None for r in caplog.records)


async def test_picture_refresh_replaces_only_its_scoped_chunks_in_one_transaction(
    base_exists: dict[str, bool],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    doc = _document()
    doc.metadata.rag_document_id = uuid4()
    hold = AsyncMock(return_value=VectorWriterKind.DOCUMENT)
    monkeypatch.setattr(rag_document_repo, "hold_for_vector_write", hold)
    monkeypatch.setattr(rag_document_repo, "get_superseded", AsyncMock(return_value=[]))
    scope = VectorScope(tenant=uuid4(), knowledge_base_id=BASE)
    publish = AsyncMock(return_value=True)
    monkeypatch.setattr("app.services.rag_document.RAGDocumentService.complete_ingestion", publish)
    doc.metadata.doc_date = "2026-12-01"
    await _store(session).insert_document("docs", doc, scope, refresh_attempt=2)
    assert doc.metadata.doc_date == "2026-01-02"
    publish.assert_awaited_once_with(
        str(doc.metadata.rag_document_id),
        doc.id,
        chunk_count=1,
        replaced_document_id=None,
        warnings=None,
        attempt=2,
    )
    assert hold.await_args is not None
    assert hold.await_args.kwargs["refresh"] == (doc.id, 2)
    _, lock, delete, insert = session.statements
    assert "pg_advisory_xact_lock" in lock
    assert "DELETE FROM" in delete and "parent_doc_id" in delete
    assert "organization_id" in delete and "knowledge_base_id" in delete
    assert insert.lstrip().startswith("INSERT INTO")
    assert session.commits == 1
    hold.return_value = None
    with pytest.raises(KnowledgeBaseRemovedError):
        await _store(session).insert_document("docs", doc, scope, refresh_attempt=2)
    assert session.commits == 1
    assert len(session.statements) == 5
    hold.return_value = VectorWriterKind.DOCUMENT
    session.previous = None
    with pytest.raises(KnowledgeBaseRemovedError, match="replaced"):
        await _store(session).insert_document("docs", doc, scope, refresh_attempt=2)
    assert session.commits == 1
    publish.assert_awaited_once()
    assert "DELETE FROM" in session.statements[-1]


@pytest.mark.parametrize("superseded", [True, False])
async def test_an_upload_checks_its_dispatch_before_it_parses(
    worker: dict[str, Any], superseded: bool
) -> None:
    """A retry that took over while this waited must not pay for a second parse."""
    worker["result"] = IngestionResult(
        status=IngestionStatus.ERROR, error_message=REFUSAL, refused=True
    )
    job = _job()

    # Not `monkeypatch`: undone after `worker`, it would put that fixture's stub back for good.
    with patch.object(
        rag_tasks, "_dispatch_ended", new=AsyncMock(return_value=superseded)
    ) as ended:
        outcome = await rag_tasks.ingest_document(job)

    ended.assert_awaited_once_with(str(job.rag_document_id), job.attempt)
    ingest = worker["ingester"].ingest_file
    if superseded:
        assert outcome == {"status": "ended", "filename": job.source_path}
        worker["documents"].get_document.assert_not_awaited()
        ingest.assert_not_awaited()
        worker["documents"].fail_ingestion.assert_not_awaited()
    else:
        assert outcome["status"] == "refused"
        ingest.assert_awaited_once()
        build = rag_tasks.IngestionConfigService.return_value.build_processor
        assert build.await_args.kwargs["description_cache"]._attempt == job.attempt
