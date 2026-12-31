"""The services that hand background work a row they have just written (#417, #2219).

Each of these writes a row and asks for work whose first act is to read that row
back by id, on a session of its own. Started before the commit, the work looked
for a row no other transaction could see yet and gave up: an upload that answered
`{"status": "processing"}` and stayed that way, a sync log that never moved off
`running`.

Now the work is a job written on the service's own session, so it commits with
the row or not at all - `tests/integration/test_background_job_queue.py` proves
that a rolled-back enqueue leaves nothing behind. These pin each call site to
it: the job is queued on *this* session, as the right kind, carrying the ids
the worker will read back.
"""

import tempfile
import tracemalloc
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.config import settings
from app.core.exceptions import AlreadyExistsError, BadRequestError, NotFoundError
from app.repositories import rag_document_repo
from app.repositories import sync_log as sync_log_repo
from app.repositories import sync_source as sync_source_repo
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.file_storage import LocalFileStorage
from app.services.ingestion_config import IngestionConfig, IngestionConfigService, IngestionOverride
from app.services.rag_document import RAGDocumentService
from app.services.rag_sync import RAGSyncService
from app.services.sync_source import SyncSourceService
from app.worker import jobs

pytestmark = pytest.mark.anyio


@pytest.fixture
def session(monkeypatch):
    """A session with no bind: the queued job is captured before it would reach one."""
    from sqlalchemy.ext.asyncio import AsyncSession

    monkeypatch.setattr(
        "app.services.sync_source.knowledge_base_repo.list_by_collection_name",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        "app.services.rag_sync.knowledge_base_repo.get_by_id",
        AsyncMock(return_value=None),
    )
    # A retry reads its base's current settings; a base that is gone keeps the
    # document's own, which is what the retry tests below assume unless they set one.
    monkeypatch.setattr(
        "app.services.rag_document.knowledge_base_repo.get_by_id",
        AsyncMock(return_value=None),
    )
    return AsyncSession()


@pytest.fixture
def queued(monkeypatch) -> list[tuple[object, jobs.TaskKind, jobs.Payload, dict[str, object]]]:
    """Every `enqueue` the services make, with the session it was made on."""
    calls: list[tuple[object, jobs.TaskKind, jobs.Payload, dict[str, object]]] = []

    async def enqueue(db, task, payload, **options):
        calls.append((db, task, payload, options))
        return uuid4()

    for module in (
        "app.services.rag_sync",
        "app.services.sync_source",
        "app.services.rag_document",
    ):
        monkeypatch.setattr(f"{module}.enqueue", enqueue)
    return calls


async def test_a_local_sync_is_queued_on_the_session_that_wrote_its_log(
    session, queued, monkeypatch
) -> None:
    sync_log = SimpleNamespace(id=uuid4())
    kb_id = uuid4()
    monkeypatch.setattr(sync_log_repo, "create", AsyncMock(return_value=sync_log))

    await RAGSyncService(session).start_local_sync(
        collection_name="handbooks", mode="full", path="/srv/docs", knowledge_base_id=kb_id
    )

    [(db, task, payload, _)] = queued
    assert db is session
    assert task is jobs.SYNC_COLLECTION
    assert payload == jobs.SyncCollection(
        sync_log_id=sync_log.id,
        source="local",
        collection_name="handbooks",
        mode="full",
        path="/srv/docs",
        knowledge_base_id=kb_id,
    )


async def test_a_triggered_source_sync_is_queued_waiting_behind_any_other_sync_of_it(
    session, queued, monkeypatch
) -> None:
    source = SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        connector_type="google_drive",
        collection_name="handbooks",
        knowledge_base_id=uuid4(),
        sync_mode="full",
        is_active=True,
    )
    sync_log = SimpleNamespace(id=uuid4())
    savepoint = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())
    monkeypatch.setattr(session, "begin_nested", AsyncMock(return_value=savepoint))
    monkeypatch.setattr(sync_source_repo, "get_by_id", AsyncMock(return_value=source))
    monkeypatch.setattr(sync_log_repo, "create", AsyncMock(return_value=sync_log))

    assert await SyncSourceService(session).trigger_sync(str(source.id)) is sync_log
    savepoint.commit.assert_awaited_once()

    [(db, task, payload, options)] = queued
    assert db is session
    assert task is jobs.SYNC_SOURCE
    assert payload == jobs.SyncConnectorSource(source_id=source.id, sync_log_id=sync_log.id)
    assert options["concurrency_key"] == options["dedupe_key"] == f"sync-source:{source.id}"
    assert options["organization_id"] == source.organization_id


@pytest.mark.security
@pytest.mark.parametrize(
    ("collection_name", "knowledge_base_id"),
    [(None, None), ("handbooks", None)],
    ids=["no collection", "a collection but no base"],
)


async def test_a_source_with_nowhere_to_write_is_not_queued(
    session, queued, monkeypatch, collection_name, knowledge_base_id
) -> None:
    """A source naming a collection but no base - its base deleted, or the upgrade
    could not attribute it - is refused rather than synced by its name (#2551)."""
    source = SimpleNamespace(
        id=uuid4(),
        collection_name=collection_name,
        knowledge_base_id=knowledge_base_id,
        is_active=True,
    )
    monkeypatch.setattr(sync_source_repo, "get_by_id", AsyncMock(return_value=source))

    with pytest.raises(BadRequestError):
        await SyncSourceService(session).trigger_sync(str(source.id))

    assert queued == []


def _source() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        connector_type="google_drive",
        collection_name="handbooks",
        knowledge_base_id=uuid4(),
        sync_mode="full",
        is_active=True,
    )


def _dropping(monkeypatch, session, source, *, queued: list[object], logs: dict) -> SimpleNamespace:
    """`enqueue` drops every insert; `latest_with_dedupe_key` answers `queued` in turn."""
    savepoint = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())
    created = SimpleNamespace(id=uuid4())
    logs[created.id] = created
    monkeypatch.setattr(session, "begin_nested", AsyncMock(return_value=savepoint))
    monkeypatch.setattr(sync_source_repo, "get_by_id", AsyncMock(return_value=source))
    monkeypatch.setattr(sync_log_repo, "create", AsyncMock(return_value=created))
    monkeypatch.setattr(sync_log_repo, "get_by_id", AsyncMock(side_effect=lambda db, i: logs[i]))
    monkeypatch.setattr("app.services.sync_source.enqueue", AsyncMock(return_value=None))
    monkeypatch.setattr(
        "app.services.sync_source.background_job_repo.latest_with_dedupe_key",
        AsyncMock(side_effect=queued),
    )
    savepoint.created = created
    return savepoint


def _queued_job(source, log_id, *, status: str = "queued") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        status=status,
        payload=jobs.SYNC_SOURCE.dump(
            jobs.SyncConnectorSource(source_id=source.id, sync_log_id=log_id)
        ),
    )


async def test_a_sync_asked_for_while_one_is_queued_answers_with_that_one(
    session, monkeypatch
) -> None:
    """No log for a sync no job will ever run: it would read `running` for good."""
    source = _source()
    queued_log = SimpleNamespace(id=uuid4(), status="running")
    savepoint = _dropping(
        monkeypatch,
        session,
        source,
        queued=[_queued_job(source, queued_log.id)],
        logs={queued_log.id: queued_log},
    )

    answer = await SyncSourceService(session).trigger_sync(str(source.id))

    assert answer is queued_log
    savepoint.rollback.assert_awaited_once()
    savepoint.commit.assert_not_awaited()


async def test_a_queued_scheduled_sync_adopts_the_askers_log(session, monkeypatch) -> None:
    """The scheduler queues a sync with no log; the person who asked gets one that finishes."""
    source = _source()
    scheduled = _queued_job(source, None)
    savepoint = _dropping(monkeypatch, session, source, queued=[scheduled], logs={})
    adopt = AsyncMock(return_value=True)
    monkeypatch.setattr(
        "app.services.sync_source.background_job_repo.replace_queued_payload", adopt
    )

    answer = await SyncSourceService(session).trigger_sync(str(source.id))

    assert answer is savepoint.created
    savepoint.commit.assert_awaited_once()
    (_db, job_id, payload) = adopt.await_args.args
    assert job_id == scheduled.id
    assert jobs.SYNC_SOURCE.load(payload).sync_log_id == savepoint.created.id


async def test_a_queued_sync_claimed_before_it_was_looked_at_is_queued_behind(
    session, monkeypatch
) -> None:
    source = _source()
    savepoint = _dropping(
        monkeypatch,
        session,
        source,
        queued=[_queued_job(source, None, status="running")],
        logs={},
    )
    monkeypatch.setattr("app.services.sync_source.enqueue", AsyncMock(side_effect=[None, uuid4()]))

    answer = await SyncSourceService(session).trigger_sync(str(source.id))

    assert answer is savepoint.created
    savepoint.commit.assert_awaited_once()


async def test_a_scheduled_sync_claimed_while_adopting_is_queued_behind(
    session, monkeypatch
) -> None:
    source = _source()
    savepoint = _dropping(
        monkeypatch, session, source, queued=[_queued_job(source, None), None], logs={}
    )
    monkeypatch.setattr(
        "app.services.sync_source.background_job_repo.replace_queued_payload",
        AsyncMock(return_value=False),
    )
    monkeypatch.setattr("app.services.sync_source.enqueue", AsyncMock(side_effect=[None, uuid4()]))

    assert await SyncSourceService(session).trigger_sync(str(source.id)) is savepoint.created


async def test_dropped_twice_with_nothing_queued_is_a_bug_not_an_answer(
    session, monkeypatch
) -> None:
    source = _source()
    _dropping(monkeypatch, session, source, queued=[None, None], logs={})

    with pytest.raises(AssertionError, match="dropped as queued twice"):
        await SyncSourceService(session).trigger_sync(str(source.id))


async def test_an_uploaded_document_is_queued_for_parsing_on_the_session_that_wrote_it(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    """The upload path, which is where #417 was actually noticed."""
    document = SimpleNamespace(id=uuid4(), organization_id=uuid4())
    collection = SimpleNamespace(
        collection_name="handbooks",
        embedding_model="text-embedding-3-small",
        embedding_provider="openai",
        scope="org",
        embedding_dim=1536,
        ingestion_config=IngestionConfig().model_dump(mode="json"),
    )

    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "create", AsyncMock(return_value=document))
    monkeypatch.setattr(
        IngestionConfigService, "resolved_image_model", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        "app.repositories.collection_teardown_repo.is_reserved", AsyncMock(return_value=False)
    )
    storage = SimpleNamespace(save_stream=AsyncMock(return_value="rag/handbooks/policy.txt"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)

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
        file_data=b"a policy nobody reads",
        filename="policy.txt",
        replace=False,
        vector_store=SimpleNamespace(create_collection=AsyncMock()),
    )

    assert accepted.status == "processing"
    [(db, task, payload, options)] = queued
    assert db is session
    assert task is jobs.INGEST_DOCUMENT
    assert isinstance(payload, jobs.IngestDocument)
    assert (payload.rag_document_id, payload.attempt, payload.replace) == (document.id, 1, False)
    assert Path(payload.filepath).read_bytes() == b"a policy nobody reads"
    # One file per dispatch, so a retry's copy is never the one an ended job removes.
    assert Path(payload.filepath) == tmp_path / "_rag_tmp" / f"{document.id}-1.txt"
    assert options["organization_id"] == document.organization_id


async def test_a_streamed_upload_is_stored_and_queued_without_being_held_whole(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    """A request passes its spooled file, read or not, and both copies are complete."""
    size = 24 * 2**20
    document = SimpleNamespace(id=uuid4(), organization_id=uuid4())
    collection = SimpleNamespace(
        collection_name="handbooks",
        embedding_model="text-embedding-3-small",
        embedding_provider="openai",
        scope="org",
        embedding_dim=1536,
        ingestion_config=IngestionConfig().model_dump(mode="json"),
    )
    create = AsyncMock(return_value=document)
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "create", create)
    monkeypatch.setattr(
        IngestionConfigService, "resolved_image_model", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        "app.repositories.collection_teardown_repo.is_reserved", AsyncMock(return_value=False)
    )
    monkeypatch.setattr(session, "scalar", AsyncMock(return_value=None))
    storage = LocalFileStorage(tmp_path / "stored")
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)

    with tempfile.TemporaryFile() as upload:
        for _ in range(24):
            upload.write(b"x" * 2**20)
        tracemalloc.start()
        try:
            await RAGDocumentService(session).dispatch_upload(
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
                file_data=upload,
                filename="policy.txt",
                replace=False,
                vector_store=SimpleNamespace(create_collection=AsyncMock()),
            )
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

    assert create.await_args.kwargs["filesize"] == size
    assert (tmp_path / "stored" / create.await_args.kwargs["storage_path"]).stat().st_size == size
    [(_, _, payload, _)] = queued
    assert Path(payload.filepath).stat().st_size == size
    assert peak < size / 2


async def test_an_upload_to_a_name_mid_teardown_is_refused(session, monkeypatch) -> None:
    """A write to a reserved collection name is refused the way a claim of one is: the
    durable drop frees the name only after the table is gone, and a write slipped into
    that window would recreate the table the drop then destroys, orphaning this row and
    losing its vectors (#1364). Refused before the file is stored, so nothing to unlink.
    """
    collection = SimpleNamespace(
        collection_name="handbooks",
        embedding_model="text-embedding-3-small",
        embedding_provider="openai",
        scope="org",
        embedding_dim=1536,
        ingestion_config=IngestionConfig().model_dump(mode="json"),
    )
    monkeypatch.setattr(
        "app.repositories.collection_teardown_repo.is_reserved", AsyncMock(return_value=True)
    )
    save = AsyncMock()
    monkeypatch.setattr(
        "app.services.rag_document.get_file_storage", lambda: SimpleNamespace(save_stream=save)
    )

    with pytest.raises(AlreadyExistsError):
        await RAGDocumentService(session).dispatch_upload(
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
            file_data=b"a policy nobody reads",
            filename="policy.txt",
            replace=False,
            vector_store=SimpleNamespace(create_collection=AsyncMock()),
        )

    save.assert_not_awaited()


def _failed_document() -> SimpleNamespace:
    """A document whose ingestion failed, with the file the upload kept."""
    return SimpleNamespace(
        id=uuid4(),
        status="error",
        storage_path="rag/handbooks/policy.txt",
        collection_name="handbooks",
        filename="policy.txt",
        ingestion_attempt=1,
        parse_state=None,
        organization_id=uuid4(),
        knowledge_base_id=uuid4(),
        filetype="txt",
        ingestion_config={"pdf_parser": "pymupdf", "ocr": False},
        ingestion_override={"chunk_size": 1000},
        image_description_model=None,
    )


async def test_a_retry_parses_with_the_collections_settings_as_they_are_now(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    """A file that failed because OCR was off is retried after turning OCR on.

    The base's current settings apply, with the file's own upload override still
    on top - not the settings frozen at upload, which would fail the same way.
    """
    document = _failed_document()
    retried = SimpleNamespace(**{**vars(document), "status": "processing", "ingestion_attempt": 2})
    base = SimpleNamespace(scope="org", ingestion_config={"pdf_parser": "liteparse", "ocr": True})
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=retried))
    monkeypatch.setattr(
        "app.services.rag_document.knowledge_base_repo.get_by_id", AsyncMock(return_value=base)
    )
    storage = SimpleNamespace(load=AsyncMock(return_value=b"a policy nobody reads"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)

    await RAGDocumentService(session).retry_ingestion(str(document.id))

    stored = IngestionConfig.model_validate(document.ingestion_config)
    assert (stored.pdf_parser.value, stored.ocr, stored.chunk_size) == ("liteparse", True, 1000)
    assert len(queued) == 1


async def test_a_retry_with_pending_upload_settings_uses_them_instead_of_the_files_own(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    """Retrying is adding the file again, so the departures pending for the next
    uploads apply - and replace the ones the file was uploaded with."""
    document = _failed_document()
    retried = SimpleNamespace(**{**vars(document), "status": "processing", "ingestion_attempt": 2})
    base = SimpleNamespace(scope="org", ingestion_config={"pdf_parser": "liteparse", "ocr": False})
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=retried))
    monkeypatch.setattr(
        "app.services.rag_document.knowledge_base_repo.get_by_id", AsyncMock(return_value=base)
    )
    storage = SimpleNamespace(load=AsyncMock(return_value=b"a policy nobody reads"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)

    await RAGDocumentService(session).retry_ingestion(
        str(document.id), override=IngestionOverride(ocr=True)
    )

    stored = IngestionConfig.model_validate(document.ingestion_config)
    assert (stored.ocr, stored.chunk_size) == (True, IngestionConfig().chunk_size)
    assert document.ingestion_override == {"ocr": True}


async def test_a_retry_with_nothing_pending_uses_the_collections_settings_alone(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    """What a Revert leaves: no pending departures, so none of the file's old ones."""
    document = _failed_document()
    retried = SimpleNamespace(**{**vars(document), "status": "processing", "ingestion_attempt": 2})
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=retried))
    monkeypatch.setattr(
        "app.services.rag_document.knowledge_base_repo.get_by_id",
        AsyncMock(
            return_value=SimpleNamespace(scope="org", ingestion_config={"pdf_parser": "pymupdf"})
        ),
    )
    storage = SimpleNamespace(load=AsyncMock(return_value=b"a policy nobody reads"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)

    await RAGDocumentService(session).retry_ingestion(
        str(document.id), override=IngestionOverride()
    )

    # The file was uploaded with chunk_size 1000; a Revert in the console leaves
    # nothing pending, and the retry then reads the collection as it is.
    assert IngestionConfig.model_validate(document.ingestion_config).chunk_size == (
        IngestionConfig().chunk_size
    )
    assert document.ingestion_override is None


async def test_a_retry_of_a_document_whose_base_is_gone_lays_the_override_on_its_last_settings(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    document = _failed_document()
    retried = SimpleNamespace(**{**vars(document), "status": "processing", "ingestion_attempt": 2})
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=retried))
    storage = SimpleNamespace(load=AsyncMock(return_value=b"a policy nobody reads"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)

    await RAGDocumentService(session).retry_ingestion(
        str(document.id), override=IngestionOverride(chunk_size=500)
    )

    assert IngestionConfig.model_validate(document.ingestion_config).chunk_size == 500


async def test_a_retry_the_current_parser_cannot_read_is_refused_and_changes_nothing(
    session, queued, monkeypatch
) -> None:
    document = _failed_document()
    document.filetype = "pptx"
    update = AsyncMock()
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "update_status", update)
    monkeypatch.setattr(
        "app.services.rag_document.knowledge_base_repo.get_by_id",
        AsyncMock(
            return_value=SimpleNamespace(scope="org", ingestion_config={"pdf_parser": "pymupdf"})
        ),
    )

    with pytest.raises(BadRequestError, match=r"no longer reads '\.pptx'"):
        await RAGDocumentService(session).retry_ingestion(str(document.id))

    update.assert_not_awaited()
    assert queued == []
    assert document.ingestion_config == {"pdf_parser": "pymupdf", "ocr": False}


async def test_a_retry_through_the_api_without_a_body_keeps_the_files_own(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    document = _failed_document()
    retried = SimpleNamespace(**{**vars(document), "status": "processing", "ingestion_attempt": 2})
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=retried))
    monkeypatch.setattr(
        "app.services.rag_document.knowledge_base_repo.get_by_id",
        AsyncMock(
            return_value=SimpleNamespace(scope="org", ingestion_config={"pdf_parser": "pymupdf"})
        ),
    )
    storage = SimpleNamespace(load=AsyncMock(return_value=b"a policy nobody reads"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)

    await RAGDocumentService(session).retry_ingestion(str(document.id))

    assert IngestionConfig.model_validate(document.ingestion_config).chunk_size == 1000
    assert document.ingestion_override == {"chunk_size": 1000}


async def test_retrying_a_failed_document_parses_it_again(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    """#441: the retry endpoint reported queueing a parse and queued nothing.

    A retry that only moves the row to `processing` and clears the error is
    worse than the failure it was asked to fix - the diagnosis is gone and the
    document waits for a worker that was never told about it.
    """
    document = _failed_document()
    retried = SimpleNamespace(**{**vars(document), "status": "processing", "ingestion_attempt": 2})

    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=retried))
    storage = SimpleNamespace(load=AsyncMock(return_value=b"a policy nobody reads"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)

    await RAGDocumentService(session).retry_ingestion(str(document.id))

    [(db, task, payload, _)] = queued
    assert (db, task) == (session, jobs.INGEST_DOCUMENT)
    assert isinstance(payload, jobs.IngestDocument)
    assert (payload.rag_document_id, payload.replace, payload.attempt) == (document.id, True, 2), (
        "a retry must replace what the first attempt indexed, or a document "
        "that half-succeeded is represented twice in the collection"
    )
    assert payload.replace_own_only, "and only that - never another upload's copy of the file"
    storage.load.assert_awaited_once_with("rag/handbooks/policy.txt")
    assert Path(payload.filepath) == tmp_path / "_rag_tmp" / f"{document.id}-2.txt"


async def test_retrying_a_document_conditions_the_write_on_the_attempt_it_read(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    """Two concurrent retries reading the same `ingestion_attempt` must not
    both win - the same "still current, not just read-then-write" guarantee
    `complete_ingestion`/`fail_ingestion` already condition their own writes
    on. An unconditional write here let two racing retries both compute
    `new_attempt=2` and dispatch two parses under one occurrence id."""
    document = _failed_document()
    retried = SimpleNamespace(**{**vars(document), "status": "processing"})

    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    update = AsyncMock(return_value=retried)
    monkeypatch.setattr(rag_document_repo, "update_status", update)
    storage = SimpleNamespace(load=AsyncMock(return_value=b"a policy nobody reads"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)

    await RAGDocumentService(session).retry_ingestion(str(document.id))

    assert update.call_args.kwargs["expected_attempt"] == document.ingestion_attempt


@pytest.mark.parametrize(("minutes_ago", "claim_won"), [(1, True), (6, False), (6, True)])
@pytest.mark.parametrize("reported", [False, True])
async def test_processing_retry_requires_a_stalled_milestone_that_has_not_changed(
    session, queued, monkeypatch, tmp_path: Path, minutes_ago: int, claim_won: bool, reported: bool
) -> None:
    document = _failed_document()
    document.status = "processing"
    document.updated_at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    document.ingestion_progress = (
        {
            "stage": "reading_pages",
            "completed": 1,
            "total": 10,
            "milestone_at": document.updated_at.isoformat(),
            "dispatch_attempt": 1,
            "queue_attempt": 1,
        }
        if reported
        else None
    )
    retried = SimpleNamespace(**{**vars(document), "ingestion_attempt": 2})
    update = AsyncMock(return_value=retried if claim_won else None)
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "update_status", update)
    monkeypatch.setattr(rag_document_repo, "is_parsing", AsyncMock(return_value=False))
    # The unit session has no bind; retry looks up ingest jobs before deciding
    # whether a processing row is still queued or stalled.
    monkeypatch.setattr("app.services.rag_document._ingest_jobs", AsyncMock(return_value={}))
    storage = SimpleNamespace(load=AsyncMock(return_value=b"original"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)
    service = RAGDocumentService(session)

    if minutes_ago == 1:
        with pytest.raises(BadRequestError, match="Only failed, stored or stalled"):
            await service.retry_ingestion(str(document.id))
        update.assert_not_awaited()
    else:
        if claim_won:
            await service.retry_ingestion(str(document.id))
        else:
            with pytest.raises(BadRequestError, match="no longer stalled"):
                await service.retry_ingestion(str(document.id))
        assert update.await_args.kwargs["retrying_stalled"] is True
        assert update.await_args.kwargs["stalled_progress"] == document.ingestion_progress

    if minutes_ago == 6 and claim_won:
        [(_, task, payload, _)] = queued
        assert task == jobs.INGEST_DOCUMENT
        assert isinstance(payload, jobs.IngestDocument)
        assert (payload.rag_document_id, payload.attempt) == (document.id, 2)
    else:
        assert queued == []


async def test_retrying_a_document_with_no_stored_file_is_refused(session, monkeypatch) -> None:
    """Documents ingested before uploads kept their file have nothing to re-read."""
    document = _failed_document()
    document.storage_path = ""
    update = AsyncMock()
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "update_status", update)

    with pytest.raises(BadRequestError):
        await RAGDocumentService(session).retry_ingestion(str(document.id))

    # The row keeps the error that explains it: a refusal must not clear the
    # diagnosis on the way out, which is what made #441 one-way.
    update.assert_not_awaited()


async def test_retrying_an_organizations_unfiled_document_is_refused(session, monkeypatch) -> None:
    """A row filed under no base is listed by its organization's bases, but its
    chunks are written, read and deleted as deployment-wide (`vector_scope`), so a
    retry would index it where the base listing it never looks. A last holder's
    teardown fails another organization's rows this way; they are uploaded again
    (#2568)."""
    document = _failed_document()
    document.knowledge_base_id = None
    update = AsyncMock()
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "update_status", update)

    with pytest.raises(BadRequestError, match="upload it again"):
        await RAGDocumentService(session).retry_ingestion(str(document.id))

    update.assert_not_awaited()


async def test_retrying_a_deployment_wide_unfiled_document_parses_it_again(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    """An unfiled row with no organization is an app-scoped base's, which reads
    deployment-wide chunks - where `vector_scope` writes them - so it can be
    retried (#2568)."""
    document = _failed_document()
    document.knowledge_base_id = None
    document.organization_id = None
    retried = SimpleNamespace(**{**vars(document), "status": "processing", "ingestion_attempt": 2})
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    monkeypatch.setattr(rag_document_repo, "update_status", AsyncMock(return_value=retried))
    storage = SimpleNamespace(load=AsyncMock(return_value=b"a policy nobody reads"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)

    await RAGDocumentService(session).retry_ingestion(str(document.id))

    [(_, task, _, _)] = queued
    assert task == jobs.INGEST_DOCUMENT


async def test_retrying_a_document_that_did_not_fail_is_refused_not_a_500(
    session, monkeypatch
) -> None:
    """It raised a bare `ValueError`, which the handlers can only call a 500."""
    document = _failed_document()
    document.status = "done"
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))

    with pytest.raises(BadRequestError):
        await RAGDocumentService(session).retry_ingestion(str(document.id))


async def test_a_scheduled_runs_log_is_opened_with_nothing_queued(session, monkeypatch) -> None:
    """The run is already going; queueing another would sync the source twice (#2248)."""
    source = _source()
    created = SimpleNamespace(id=uuid4())
    create = AsyncMock(return_value=created)
    monkeypatch.setattr(sync_log_repo, "create", create)
    queued = AsyncMock()
    monkeypatch.setattr("app.services.sync_source.enqueue", queued)

    log = await SyncSourceService(session).open_sync_log(source, collection_name="handbooks")

    assert log is created
    assert create.await_args.kwargs["triggered_by_user_id"] is None
    assert create.await_args.kwargs["collection_name"] == "handbooks"
    queued.assert_not_awaited()


async def test_picture_retry_preserves_settings_warning_and_dispatches_once(
    session, queued, monkeypatch, tmp_path: Path
) -> None:
    document = _failed_document()
    document.status = "done"
    document.vector_document_id = "published"
    document.ingestion_warnings = {"image_description": {"failed": 1, "total": 8}}
    document.ingestion_config = {"describe_images": True, "chunk_size": 713}
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=document))
    claim = AsyncMock(side_effect=[document, None])
    monkeypatch.setattr(rag_document_repo, "update_status", claim)
    monkeypatch.setattr(rag_document_repo, "is_parsing", AsyncMock(return_value=False))
    storage = SimpleNamespace(load=AsyncMock(return_value=b"original"))
    monkeypatch.setattr("app.services.rag_document.get_file_storage", lambda: storage)
    service = RAGDocumentService(session)
    take_settings = AsyncMock()
    monkeypatch.setattr(service, "_take_current_settings", take_settings)

    await service.retry_ingestion(str(document.id), pictures_only=True)
    with pytest.raises(NotFoundError):
        await service.retry_ingestion(str(document.id), pictures_only=True)
    take_settings.assert_not_awaited()
    assert claim.await_args is not None
    assert claim.await_args.kwargs["clear_ingestion_warnings"] is False
    assert claim.await_args.kwargs["expected_attempt"] == 1
    assert claim.await_args.kwargs["ingestion_config"] == document.ingestion_config
    [(_, task, payload, _)] = queued
    assert task == jobs.INGEST_DOCUMENT
    assert isinstance(payload, jobs.IngestDocument)
    assert payload.retry_pictures and payload.attempt == 2


@pytest.mark.parametrize(("status", "failed"), [("done", 0), ("error", 1), ("processing", 1)])
async def test_picture_retry_requires_a_finished_index_with_gaps(
    session, queued, monkeypatch, status: str, failed: int
) -> None:
    doc = _failed_document()
    doc.status = status
    doc.vector_document_id = "published"
    doc.ingestion_warnings = {"image_description": {"failed": failed, "total": 2}}
    monkeypatch.setattr(rag_document_repo, "get_by_id", AsyncMock(return_value=doc))
    with pytest.raises(BadRequestError):
        await RAGDocumentService(session).retry_ingestion(str(doc.id), pictures_only=True)
    assert not queued
