"""A stored original is parsed for a preview, and indexed only when somebody asks.

The upload keeps the file without queueing anything (`index=false`); `request_parse`
queues a `parse-document` job that writes the parsed-text snapshot and never the
vectors; the existing index path (`retry_ingestion`) then indexes the document.
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.db.models.rag_document import DocumentStatus, ParseState
from app.repositories import rag_document_repo
from app.services import rag_scratch
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.ingestion_config import IngestionConfig, IngestionConfigService
from app.services.rag.models import (
    Document,
    DocumentMetadata,
    DocumentPageChunk,
    PictureFate,
    PictureRecord,
)
from app.services.rag.parsed_snapshot import parse_snapshot_line
from app.services.rag_document import RAGDocumentService
from app.worker import jobs
from app.worker.tasks import rag_tasks

pytestmark = pytest.mark.anyio


@pytest.fixture
def session(monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSession

    monkeypatch.setattr(
        "app.services.rag_document.knowledge_base_repo.get_by_id", AsyncMock(return_value=None)
    )
    return AsyncSession()


@pytest.fixture
def queued(monkeypatch) -> list[tuple[object, jobs.TaskKind, jobs.Payload]]:
    calls: list[tuple[object, jobs.TaskKind, jobs.Payload]] = []

    async def enqueue(db, task, payload, **options):
        calls.append((db, task, payload))
        return uuid4()

    monkeypatch.setattr("app.services.rag_document.enqueue", enqueue)
    return calls


def _stored(**changes: object) -> SimpleNamespace:
    document = SimpleNamespace(
        id=uuid4(),
        status=DocumentStatus.STORED,
        storage_path="rag/handbooks/policy.pdf",
        parsed_content_path=None,
        parse_state=None,
        collection_name="handbooks",
        filename="policy.pdf",
        filetype="pdf",
        organization_id=None,
        knowledge_base_id=uuid4(),
        ingestion_config=IngestionConfig().model_dump(mode="json"),
        ingestion_override=None,
        ingestion_attempt=0,
        image_description_model=None,
    )
    vars(document).update(changes)
    return document


async def test_an_upload_not_to_be_indexed_is_stored_and_queues_nothing(
    session, queued, monkeypatch
) -> None:
    document = SimpleNamespace(id=uuid4(), organization_id=None)
    create = AsyncMock(return_value=document)
    monkeypatch.setattr(rag_document_repo, "create", create)
    monkeypatch.setattr(
        IngestionConfigService, "resolved_image_model", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        "app.repositories.collection_teardown_repo.is_reserved", AsyncMock(return_value=False)
    )
    storage = SimpleNamespace(save_stream=AsyncMock(return_value="rag/handbooks/policy.txt"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)
    collection = SimpleNamespace(
        collection_name="handbooks",
        embedding_model="text-embedding-3-small",
        embedding_provider="openai",
        scope="org",
        embedding_dim=1536,
        ingestion_config=IngestionConfig().model_dump(mode="json"),
    )

    monkeypatch.setattr(session, "scalar", AsyncMock(return_value=None))
    accepted = await RAGDocumentService(session).dispatch_upload(
        ctx=Principal(
            user_id=uuid4(),
            organization_id=uuid4(),
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        collection=collection,
        file_data=b"a policy",
        filename="policy.txt",
        replace=False,
        vector_store=SimpleNamespace(create_collection=AsyncMock()),
        index=False,
    )

    assert accepted.status == DocumentStatus.STORED
    assert create.await_args.kwargs["status"] == DocumentStatus.STORED
    assert queued == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"status": DocumentStatus.DONE}, "Only a stored original"),
        ({"storage_path": ""}, "Only a stored original"),
        ({"knowledge_base_id": None}, "Choose a knowledge base"),
        ({"parse_state": ParseState.PARSING}, "already being parsed"),
    ],
)
async def test_a_parse_is_refused_for_what_is_not_a_waiting_original(
    session, queued, monkeypatch, changes: dict[str, object], message: str
) -> None:
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=_stored(**changes)))

    with pytest.raises(BadRequestError, match=message):
        await RAGDocumentService(session).request_parse(str(uuid4()), override=None)

    assert queued == []


async def test_a_parse_another_request_started_first_is_refused(
    session, queued, monkeypatch
) -> None:
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=_stored()))
    monkeypatch.setattr(rag_document_repo, "start_parse", AsyncMock(return_value=None))

    with pytest.raises(BadRequestError, match="already being parsed"):
        await RAGDocumentService(session).request_parse(str(uuid4()), override=None)

    assert queued == []


@pytest.mark.security
async def test_a_parse_is_checked_against_the_budget(session, queued, monkeypatch) -> None:
    monkeypatch.setattr(
        rag_document_repo, "get_by_id", AsyncMock(return_value=_stored(organization_id=uuid4()))
    )
    monkeypatch.setattr(
        "app.services.rag_document.assert_organization_within_budget",
        AsyncMock(side_effect=BadRequestError(message="budget spent")),
    )

    with pytest.raises(BadRequestError, match="budget spent"):
        await RAGDocumentService(session).request_parse(str(uuid4()), override=None)

    assert queued == []


async def test_a_parse_copies_the_file_queues_the_job_and_drops_the_old_snapshot(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    document = _stored(parsed_content_path="rag/handbooks/_parsed/old.jsonl")
    started = _stored(id=document.id, parse_state=ParseState.PARSING)
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "FILE_STORAGE_BACKEND", "local")
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    start = AsyncMock(return_value=started)
    monkeypatch.setattr(rag_document_repo, "start_parse", start)
    storage = SimpleNamespace(load=AsyncMock(return_value=b"%PDF bytes"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)
    deferred: list[str] = []

    def spawn(db, coro, *, name):
        coro.close()
        deferred.append(name)

    monkeypatch.setattr("app.core.background.spawn_after_commit", spawn)

    result = await RAGDocumentService(session).request_parse(str(document.id), override=None)

    assert result is started
    [(db, task, payload)] = queued
    assert db is session
    assert task is jobs.PARSE_DOCUMENT
    assert isinstance(payload, jobs.ParseDocument)
    assert payload.rag_document_id == document.id
    # The job carries the dispatch the row was marked with, and only it settles the parse.
    assert start.await_args.kwargs == {"dispatch": payload.dispatch}
    copy = Path(payload.filepath)
    assert copy.read_bytes() == b"%PDF bytes"
    assert copy.parent == tmp_path / "_rag_tmp"
    assert copy.name.startswith(f"{document.id}-preview-") and copy.suffix == ".pdf"
    assert deferred == ["delete-parsed-snapshot"]


async def test_with_object_storage_the_worker_reads_the_file_itself(
    session, queued, monkeypatch
) -> None:
    document = _stored()
    monkeypatch.setattr(settings, "FILE_STORAGE_BACKEND", "s3")
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "start_parse", AsyncMock(return_value=document))
    storage = SimpleNamespace(load=AsyncMock())
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)

    await RAGDocumentService(session).request_parse(str(document.id), override=None)

    storage.load.assert_not_awaited()
    assert len(queued) == 1


async def test_an_original_still_parsing_is_not_indexed(session, queued, monkeypatch) -> None:
    monkeypatch.setattr(
        rag_document_repo,
        "get_by_id",
        AsyncMock(return_value=_stored(parse_state=ParseState.PARSING)),
    )

    with pytest.raises(BadRequestError, match="still being parsed"):
        await RAGDocumentService(session).retry_ingestion(str(uuid4()))

    assert queued == []


@pytest.mark.parametrize(("parsing", "refusal"), [(True, BadRequestError), (False, NotFoundError)])
async def test_a_preview_admitted_while_indexing_was_admitted_refuses_the_index(
    session, queued, monkeypatch, parsing, refusal
) -> None:
    """The parsing check reads the row before awaits; the claim re-checks it atomically.

    Otherwise the row went `processing` while still `parsing`, neither preview
    settlement - both need a stored original - cleared it, and every later
    retry was refused as still parsing.
    """
    monkeypatch.setattr(
        rag_document_repo,
        "get_by_id",
        AsyncMock(return_value=_stored(status=DocumentStatus.ERROR)),
    )
    monkeypatch.setattr(RAGDocumentService, "_take_current_settings", AsyncMock())
    monkeypatch.setattr(
        "app.services.rag_document.get_file_storage",
        lambda: SimpleNamespace(load=AsyncMock(return_value=b"%PDF-")),
    )
    claim = AsyncMock(return_value=None)
    monkeypatch.setattr(rag_document_repo, "update_status", claim)
    monkeypatch.setattr(rag_document_repo, "is_parsing", AsyncMock(return_value=parsing))

    with pytest.raises(refusal):
        await RAGDocumentService(session).retry_ingestion(str(uuid4()))

    assert claim.await_args.kwargs["unless_parsing"] is True
    assert queued == []


async def test_a_preview_settles_on_the_row_through_the_repository(session, monkeypatch) -> None:
    settle = AsyncMock(return_value=True)
    monkeypatch.setattr(rag_document_repo, "settle_parse", settle)
    doc_id = uuid4()
    dispatch = uuid4()
    service = RAGDocumentService(session)

    picture = PictureRecord(
        page_num=2,
        fate=PictureFate.DESCRIBED,
        bbox=(10, 20, 110, 220),
        page_size=(595, 842),
        description="A wiring diagram.",
    )
    assert await service.complete_parse(
        str(doc_id), dispatch=dispatch, parsed_content_path="p.jsonl", pictures=[picture]
    )
    assert await service.fail_parse(str(doc_id), dispatch=dispatch, error_message="unreadable")

    assert settle.await_args_list[0].kwargs == {
        "dispatch": dispatch,
        "state": ParseState.PARSED,
        "parsed_content_path": "p.jsonl",
        "pictures": [
            {
                "page_num": 2,
                "fate": "described",
                "bbox": [10.0, 20.0, 110.0, 220.0],
                "page_size": [595.0, 842.0],
                "description": "A wiring diagram.",
                "scan": False,
                "reason": None,
                "refers_to": None,
            }
        ],
    }
    assert settle.await_args_list[1].kwargs == {
        "dispatch": dispatch,
        "state": ParseState.FAILED,
        "error_message": "unreadable",
    }


def test_each_preview_dispatch_gets_its_own_copy(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    doc_id = uuid4()

    first = rag_scratch.preview_scratch_path(doc_id, filename="A.PDF")
    second = rag_scratch.preview_scratch_path(doc_id, filename="A.PDF")

    assert first != second
    assert first.suffix == ".pdf"


class _Worker:
    """The worker's collaborators: its sessions, the document service, the storage."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, record: object) -> None:
        @asynccontextmanager
        async def context():
            yield object()

        monkeypatch.setattr(rag_tasks, "get_worker_db_context", context)
        self.documents = MagicMock(
            get_document=AsyncMock(return_value=record),
            complete_parse=AsyncMock(return_value=True),
            fail_parse=AsyncMock(return_value=True),
        )
        monkeypatch.setattr(
            "app.services.rag_document.RAGDocumentService", lambda _db: self.documents
        )
        self.saved: dict[str, bytes] = {}

        async def save(directory: str, filename: str, data: bytes) -> str:
            path = f"{directory}/{filename}"
            self.saved[path] = data
            return path

        self.storage = SimpleNamespace(save=save, delete=AsyncMock())
        monkeypatch.setattr(rag_tasks, "get_file_storage", lambda: self.storage)
        self.parsed = _parsed()
        self.processor = MagicMock(process_file=AsyncMock(return_value=self.parsed))
        self.build = AsyncMock(return_value=self.processor)
        monkeypatch.setattr(IngestionConfigService, "build_processor", self.build)
        monkeypatch.setattr(rag_tasks, "_record_embedding_spend", AsyncMock())
        monkeypatch.setattr(settings, "FILE_STORAGE_BACKEND", "local")
        self.copy = tmp_path / "_rag_tmp" / "copy.pdf"
        self.copy.parent.mkdir(parents=True)
        self.copy.write_bytes(b"%PDF")
        monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))

    def job(self) -> jobs.ParseDocument:
        return jobs.ParseDocument(
            rag_document_id=uuid4(),
            dispatch=uuid4(),
            collection_name="handbooks",
            filepath=str(self.copy),
            source_path="policy.pdf",
        )


def _parsed() -> Document:
    chunk = {"content": "", "page_num": 1}
    document = Document(
        pages=[],
        metadata=DocumentMetadata(filename="policy.pdf", filesize=4, filetype="pdf"),
        chunked_pages=[
            DocumentPageChunk(**chunk, chunk_content="First chunk.", chunk_num=0),
            DocumentPageChunk(**chunk, chunk_content="Second chunk.", chunk_num=1),
        ],
    )
    document.pictures = [PictureRecord(page_num=1, fate=PictureFate.TOO_SMALL)]
    return document


async def test_the_worker_writes_the_snapshot_and_records_it(monkeypatch, tmp_path: Path) -> None:
    worker = _Worker(monkeypatch, tmp_path, _stored())
    job = worker.job()

    outcome = await rag_tasks.parse_document(job)

    assert outcome == {"status": "parsed", "filename": "policy.pdf", "chunks": 2}
    [(path, data)] = worker.saved.items()
    assert path == f"rag/handbooks/_parsed/{job.rag_document_id}.jsonl"
    chunks = [parse_snapshot_line(line) for line in data.splitlines()]
    assert [(c.page_num, c.chunk_num, c.content) for c in chunks] == [
        (1, 0, "First chunk."),
        (1, 1, "Second chunk."),
    ]
    worker.documents.complete_parse.assert_awaited_once_with(
        str(job.rag_document_id),
        dispatch=job.dispatch,
        parsed_content_path=path,
        pictures=worker.parsed.pictures,
    )
    # A preview is the parser alone: the model is resolved, never asked.
    assert worker.build.await_args.kwargs["defer_model"] is True
    assert not worker.copy.exists()


async def test_a_snapshot_nobody_waits_for_any_more_is_removed(monkeypatch, tmp_path: Path) -> None:
    worker = _Worker(monkeypatch, tmp_path, _stored())
    worker.documents.complete_parse = AsyncMock(return_value=False)

    outcome = await rag_tasks.parse_document(worker.job())

    assert outcome["status"] == "ended"
    worker.storage.delete.assert_awaited_once_with(next(iter(worker.saved)))


async def test_a_document_deleted_before_its_preview_ends_the_job(
    monkeypatch, tmp_path: Path
) -> None:
    worker = _Worker(monkeypatch, tmp_path, _stored())
    worker.documents.get_document = AsyncMock(side_effect=NotFoundError(message="gone"))

    outcome = await rag_tasks.parse_document(worker.job())

    assert outcome == {"status": "deleted", "filename": "policy.pdf"}
    assert worker.saved == {}
    assert not worker.copy.exists()


async def test_a_failed_parse_is_summarized_on_the_row_and_raised(
    monkeypatch, tmp_path: Path
) -> None:
    worker = _Worker(monkeypatch, tmp_path, _stored())
    worker.processor.process_file = AsyncMock(side_effect=ValueError("secret page text"))

    with pytest.raises(ValueError):
        await rag_tasks.parse_document(worker.job())

    message = worker.documents.fail_parse.await_args.kwargs["error_message"]
    assert message.startswith("The file could not be read")
    assert "secret page text" not in message
    assert not worker.copy.exists()


async def test_a_failure_that_cannot_be_recorded_is_logged_by_the_handler(
    monkeypatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    worker = _Worker(monkeypatch, tmp_path, _stored())
    worker.processor.process_file = AsyncMock(side_effect=ValueError("unreadable"))
    worker.documents.fail_parse = AsyncMock(side_effect=SQLAlchemyError("down"))
    caplog.set_level(logging.ERROR)

    with pytest.raises(ValueError):
        await rag_tasks.parse_document(worker.job())

    assert "Could not record the failed preview" in caplog.text


async def test_a_lost_preview_is_failed_and_its_copy_removed(monkeypatch, tmp_path: Path) -> None:
    worker = _Worker(monkeypatch, tmp_path, _stored())
    job = worker.job()

    await rag_tasks.settle_lost_parse(job, "killed")

    assert worker.documents.fail_parse.await_args.kwargs["error_message"].startswith(
        "The parse stopped"
    )
    # Settled as this job's parse: a parse a retry started since is not this one.
    assert worker.documents.fail_parse.await_args.kwargs["dispatch"] == job.dispatch
    assert not worker.copy.exists()


async def test_the_settler_raises_a_failure_it_cannot_record(monkeypatch, tmp_path: Path) -> None:
    worker = _Worker(monkeypatch, tmp_path, _stored())
    worker.documents.fail_parse = AsyncMock(side_effect=SQLAlchemyError("down"))

    with pytest.raises(SQLAlchemyError):
        await rag_tasks.settle_lost_parse(worker.job(), "killed")

    assert not worker.copy.exists()


async def test_an_index_after_a_preview_asks_the_model(monkeypatch, tmp_path: Path) -> None:
    """The preview left the pictures for the index, so the index reads with the model."""
    record = _stored(parse_state=ParseState.PARSED, organizational_unit=None)
    worker = _Worker(monkeypatch, tmp_path, record)
    monkeypatch.setattr(rag_tasks.knowledge_base_repo, "get_by_id", AsyncMock(return_value=None))

    @asynccontextmanager
    async def ingester(**_kwargs):
        yield SimpleNamespace(ingest_file=AsyncMock(side_effect=RuntimeError("stop here")))

    monkeypatch.setattr(rag_tasks, "_ingestion_service", ingester)
    monkeypatch.setattr(rag_tasks, "_fail_document", AsyncMock())

    with pytest.raises(RuntimeError):
        await rag_tasks._run_ingestion(
            str(uuid4()), "handbooks", str(worker.copy), "policy.pdf", True, 1
        )

    assert "defer_model" not in worker.build.await_args.kwargs


async def test_a_polled_document_reports_its_preview_parse(session) -> None:
    document = _stored(
        parse_state=ParseState.PARSED,
        parsed_content_path="rag/handbooks/_parsed/policy.jsonl",
        filesize=10,
        error_message=None,
        vector_document_id=None,
        chunk_count=0,
        created_at=None,
        completed_at=None,
        organizational_unit=None,
        ingestion_warnings=None,
        embedding_model=None,
    )

    item = await RAGDocumentService(session).tracked(document)

    assert (item.parse_state, item.has_parsed_content) == ("parsed", True)


async def test_a_parse_settles_only_for_the_dispatch_that_started_it() -> None:
    """A job a retry has replaced cannot fail or complete the parse that replaced it."""
    from sqlalchemy.dialects import postgresql

    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    db = MagicMock(execute=AsyncMock(return_value=result))
    dispatch = uuid4()

    settled = await rag_document_repo.settle_parse(
        db, uuid4(), dispatch=dispatch, state=ParseState.FAILED, error_message="stopped"
    )

    assert settled is False
    statement = db.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    assert "rag_documents.parse_dispatch = " in str(statement)
    assert dispatch in statement.params.values()


async def test_a_parse_is_started_under_its_dispatch() -> None:
    from sqlalchemy.dialects import postgresql

    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    db = MagicMock(execute=AsyncMock(return_value=result))
    dispatch = uuid4()

    assert await rag_document_repo.start_parse(db, uuid4(), dispatch=dispatch) is None

    statement = db.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    assert "parse_dispatch=" in str(statement).replace(" ", "")
    assert dispatch in statement.params.values()


async def test_a_preview_its_reader_would_refuse_is_failed_before_it_is_written(
    monkeypatch, tmp_path: Path
) -> None:
    from app.services.rag import parsed_snapshot

    worker = _Worker(monkeypatch, tmp_path, _stored())
    monkeypatch.setattr(parsed_snapshot, "MAX_SNAPSHOT_CHUNKS", 1)

    with pytest.raises(BadRequestError):
        await rag_tasks.parse_document(worker.job())

    assert worker.saved == {}
    worker.documents.complete_parse.assert_not_awaited()
    message = worker.documents.fail_parse.await_args.kwargs["error_message"]
    assert message.startswith("This file parses into 2 chunks; a preview shows at most 1.")
    assert not worker.copy.exists()
