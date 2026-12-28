"""What a connector sync remembers, and what it puts right before it reads (#987).

Two behaviours `_sync_source` has on top of the listing and removal
`tests/test_sync_removal.py` covers:

- **An unchanged source stops early.** A connector's `remote_version`, stored
  after a clean run with a fingerprint of the configuration, lets the next run
  that finds the same pair skip listing entirely - for a repository, one
  `ls-remote` instead of a clone.
- **What a dead run left half-ingested is settled first.** A worker killed
  between storing a file's vectors and recording their id leaves a `PROCESSING`
  row and vectors nothing tracks; the next run clears them and ingests the file
  again, rather than skipping it as unchanged and leaving vectors a removal can
  never find.

The connector here is a real `BaseSyncConnector` subclass, so the hooks it does
not override are the base's own answers rather than a mock's.
"""

import hashlib
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.exceptions import BadRequestError
from app.core.secret_kinds import StorableSecret
from app.db.models.rag_document import DocumentStatus
from app.db.vector_tables import VectorScope
from app.services.rag.connectors import (
    BaseSyncConnector,
    ConnectorConfig,
    RemoteFile,
    RemoteListing,
    SourceChangedDuringSync,
    SourceCredentialRefused,
)
from app.services.rag.models import DocumentInfo, IngestionStatus
from app.services.sync_source import SyncState, sync_fingerprint
from app.worker.tasks import rag_tasks

pytestmark = pytest.mark.anyio

CONFIG = {"repository_url": "https://git.test/acme/handbook.git"}
ROOT = "fake://handbook@main/"
KB_ID = uuid.uuid4()
ORG_ID = uuid.uuid4()
SOURCE_ID = uuid.uuid4()


class _Connector(BaseSyncConnector):
    """A source whose version, listing and failures a test decides."""

    CONNECTOR_TYPE = "fake"

    def __init__(
        self,
        *,
        files: list[str],
        version: str | None = "sha-2",
        listing_error: Exception | None = None,
        version_error: Exception | None = None,
        fetch_error: Exception | None = None,
        fetch_errors: dict[str, Exception] | None = None,
        complete: bool = True,
        revisions: dict[str, str] | None = None,
    ) -> None:
        self.files = files
        self.revisions = revisions or {}
        self.downloaded: list[str] = []
        self.fetch_errors = fetch_errors or {}
        self.complete = complete
        self.version = version
        self.version_error = version_error
        self.fetch_error = fetch_error
        self.listing_error = listing_error
        self.listed = 0
        self.closed = 0
        self.previous: list[str | None] = []

    async def remote_version(
        self, config: ConnectorConfig, credential: StorableSecret | None, previous: str | None
    ) -> str | None:
        self.previous.append(previous)
        if self.version_error is not None:
            raise self.version_error
        return self.version

    async def list_files(
        self, config: ConnectorConfig, credential: StorableSecret | None
    ) -> RemoteListing:
        self.listed += 1
        if self.listing_error is not None:
            raise self.listing_error
        return RemoteListing(
            files=[
                RemoteFile(
                    id=name,
                    name=name,
                    source_path=f"{ROOT}{name}",
                    revision=self.revisions.get(name),
                )
                for name in self.files
            ],
            complete=self.complete,
        )

    async def aclose(self) -> None:
        self.closed += 1

    async def _fetch(
        self,
        file: RemoteFile,
        dest_path: Path,
        config: ConnectorConfig,
        credential: StorableSecret | None,
    ) -> None:
        self.downloaded.append(file.id)
        error = self.fetch_errors.get(file.id, self.fetch_error)
        if error is not None:
            raise error
        dest_path.write_text(f"contents of {file.id}")


OPENED_ID = uuid.uuid4()


def _row(
    name: str,
    *,
    vector_id: str | None = None,
    status: str = DocumentStatus.PROCESSING,
    knowledge_base_id: uuid.UUID | None = KB_ID,
) -> MagicMock:
    # Filed under the base these syncs resolve to unless a test says otherwise.
    return MagicMock(
        id=uuid.uuid4(),
        source_path=f"{ROOT}{name}",
        vector_document_id=vector_id,
        status=status,
        knowledge_base_id=knowledge_base_id,
    )


@dataclass
class _Store:
    """What the vector store holds, by address, and which deletes it refuses."""

    at: dict[str, list[str]] = field(default_factory=dict)
    refuses: set[str] = field(default_factory=set)
    lookup_error: Exception | None = None
    removed: list[str] = field(default_factory=list)


@dataclass
class _Run:
    answer: dict[str, Any]
    connector: _Connector
    ingest: AsyncMock
    complete: AsyncMock
    after: AsyncMock
    documents: MagicMock
    store: _Store
    vector_store: MagicMock
    forgotten: list[str] = field(default_factory=list)
    notifications: MagicMock = field(default_factory=lambda: MagicMock(sync_failed=AsyncMock()))

    @property
    def stored_state(self) -> dict[str, str] | None:
        state = self.after.await_args.kwargs["sync_state"]
        return None if state is None else state.model_dump()


def _state(
    version: str, *, mode: str = "new_only", config: dict[str, object] = CONFIG
) -> dict[str, str]:
    return SyncState(
        version=version,
        fingerprint=sync_fingerprint(config, collection_name="docs", sync_mode=mode),
    ).model_dump()


async def _sync(
    connector: _Connector,
    *,
    mode: str = "new_only",
    stored_state: dict[str, str] | None = None,
    stale: list[MagicMock] | None = None,
    settled: list[MagicMock] | None = None,
    tracked: set[str] | None = None,
    store: _Store | None = None,
    ingest_status: IngestionStatus = IngestionStatus.DONE,
    claimants: set[uuid.UUID] | None = None,
    queued_target: uuid.UUID | None = KB_ID,
    refreshed_target: uuid.UUID | None = None,
    stored: DocumentInfo | None = None,
    secret_id: uuid.UUID | None = None,
    generations: tuple[uuid.UUID | None, ...] = (),
    rebound_to: uuid.UUID | None = None,
    active: bool = True,
    rename_error: Exception | None = None,
    row_rename_error: Exception | None = None,
    complete_effect: list[Exception | None] | None = None,
    cancelled_after: int | None = None,
    cancel_checks: list[bool] | None = None,
    queued_status: str = "running",
) -> _Run:
    source = MagicMock(
        archived_at=None,
        id=SOURCE_ID,
        knowledge_base_id=KB_ID,
        is_active=active,
        connector_type="fake",
        config=dict(CONFIG),
        collection_name="docs",
        sync_mode=mode,
        organization_id=ORG_ID,
        secret_id=secret_id,
        organizational_unit=None,
        sync_state=stored_state,
    )
    after = AsyncMock()
    sources = MagicMock(get_source=AsyncMock(return_value=source), update_after_sync=after)
    complete = AsyncMock(return_value=MagicMock(), side_effect=complete_effect)
    vector_store = MagicMock(
        find_existing_document=AsyncMock(return_value=stored),
        set_source_revision=AsyncMock(),
        set_filenames=AsyncMock(side_effect=rename_error),
    )
    ingest = AsyncMock(
        return_value=MagicMock(
            status=ingest_status,
            document_id="vector-doc",
            chunk_count=1,
            replaced_document_id=None,
            error_message=None if ingest_status is IngestionStatus.DONE else "parse failed",
        )
    )
    held = store or _Store()
    run = _Run(
        answer={},
        connector=connector,
        ingest=ingest,
        complete=complete,
        after=after,
        documents=MagicMock(),
        store=held,
        vector_store=vector_store,
    )

    async def forget(row_id: str) -> None:
        run.forgotten.append(row_id)

    async def settled_at(**kwargs: Any) -> list[MagicMock]:
        return [row for row in settled or [] if row.source_path == kwargs["source_path"]]

    run.documents = MagicMock(
        create_document=AsyncMock(return_value=MagicMock(id=OPENED_ID)),
        complete_ingestion=AsyncMock(),
        fail_ingestion=AsyncMock(),
        stale_for_source=AsyncMock(return_value=stale or []),
        settled_at=AsyncMock(side_effect=settled_at),
        tracked_vector_ids=AsyncMock(return_value=tracked or set()),
        unlisted_by_source=AsyncMock(return_value=[]),
        forget_document=AsyncMock(side_effect=forget),
        claimants=AsyncMock(return_value=claimants or set()),
        claim_listed=AsyncMock(),
        refresh_names=AsyncMock(side_effect=row_rename_error),
        add_claims=AsyncMock(),
    )

    async def document_ids_at(_self: Any, _collection: str, source_path: str) -> list[str]:
        if held.lookup_error is not None:
            raise held.lookup_error
        return held.at.get(source_path, [])

    async def remove_document(_self: Any, _collection: str, document_id: str, *_: Any) -> bool:
        if document_id in held.refuses:
            return False
        held.removed.append(document_id)
        return True

    async def refresh(row: object) -> None:
        if row is source and refreshed_target is not None:
            source.knowledge_base_id = refreshed_target

    @asynccontextmanager
    async def _db() -> AsyncIterator[MagicMock]:
        yield MagicMock(
            execute=AsyncMock(), refresh=AsyncMock(side_effect=refresh), rollback=AsyncMock()
        )

    @asynccontextmanager
    async def _lock(_source_id: str) -> AsyncIterator[bool]:
        yield True

    with (
        patch.object(rag_tasks, "VectorStore", return_value=vector_store),
        patch.object(rag_tasks, "EmbeddingService", new=MagicMock()),
        patch.object(rag_tasks, "get_worker_db_context", new=_db),
        patch.object(rag_tasks, "_exclusive_source_run", new=_lock),
        # One item for two: the `with` is at Python's limit of nested blocks.
        patch.multiple(
            rag_tasks,
            _record_embedding_spend=AsyncMock(),
            _sync_cancelled=AsyncMock(
                side_effect=(
                    cancel_checks
                    if cancel_checks is not None
                    else lambda _log_id: (
                        cancelled_after is not None and run.ingest.await_count >= cancelled_after
                    )
                )
            ),
        ),
        patch.object(rag_tasks, "NotificationService", return_value=run.notifications),
        patch.object(rag_tasks, "assert_organization_within_budget", new=AsyncMock()),
        # The first generation is the one the credential was read at; the second is
        # what the vault holds when the run ends.
        patch.object(
            rag_tasks,
            "_connector_credential",
            new=AsyncMock(return_value=(None, generations[0] if generations else None)),
        ),
        patch.object(
            rag_tasks.organization_secret_repo,
            "authorization_generation",
            new=AsyncMock(side_effect=list(generations[1:])),
        ),
        patch.object(rag_tasks, "SyncSourceService", return_value=sources),
        patch.object(
            rag_tasks.sync_source_repo,
            "get_by_id",
            AsyncMock(return_value=MagicMock(secret_id=rebound_to or secret_id)),
        ),
        patch.object(
            rag_tasks.sync_log_repo,
            "get_by_id",
            AsyncMock(
                return_value=MagicMock(
                    archived_at=None,
                    collection_name="docs",
                    organization_id=ORG_ID,
                    knowledge_base_id=queued_target,
                    status=queued_status,
                )
            ),
        ),
        patch.object(
            rag_tasks,
            "_source_knowledge_base",
            new=AsyncMock(
                return_value=MagicMock(
                    id=KB_ID,
                    archived_at=None,
                    ingestion_config={},
                    embedding_model="openai:text-embedding-3-small",
                    vector_scope=VectorScope(tenant=None, knowledge_base_id=KB_ID),
                )
            ),
        ),
        patch.object(rag_tasks, "IngestionConfigService") as config_service,
        patch.object(rag_tasks.IngestionService, "ingest_file", new=ingest),
        patch.object(rag_tasks.IngestionService, "remove_document", new=remove_document),
        patch.object(rag_tasks.IngestionService, "document_ids_at", new=document_ids_at),
        patch.dict(rag_tasks.CONNECTOR_REGISTRY, {"fake": lambda: connector}),
        patch(
            "app.services.rag_sync.RAGSyncService", return_value=MagicMock(complete_sync=complete)
        ),
        patch("app.services.rag_document.RAGDocumentService", return_value=run.documents),
    ):
        config_service.return_value.build_processor = AsyncMock(return_value=MagicMock())
        config_service.return_value.resolved_image_model = AsyncMock(return_value=None)
        run.answer = await rag_tasks._run_source_sync(str(SOURCE_ID), sync_log_id=str(SOURCE_ID))
    return run


class TestAnUnchangedSourceStopsEarly:
    async def test_the_same_version_under_the_same_configuration_lists_nothing(self) -> None:
        connector = _Connector(files=["a.md"], version="sha-1")

        run = await _sync(connector, stored_state=_state("sha-1"))

        assert connector.listed == 0
        run.ingest.assert_not_awaited()
        assert run.answer["status"] == "done"

    async def test_an_early_stop_removes_nothing(self) -> None:
        """It listed nothing, which is no evidence anything went upstream."""
        run = await _sync(_Connector(files=[], version="sha-1"), stored_state=_state("sha-1"))

        run.documents.unlisted_by_source.assert_not_awaited()

    async def test_a_new_version_lists_and_records_itself(self) -> None:
        connector = _Connector(files=["a.md"], version="sha-2")

        run = await _sync(connector, stored_state=_state("sha-1"))

        assert connector.listed == 1
        assert run.answer["ingested"] == 1
        assert run.stored_state == _state("sha-2")

    async def test_the_same_version_under_another_configuration_lists_again(self) -> None:
        """A changed include pattern reads different files from the same commit."""
        connector = _Connector(files=["a.md"], version="sha-1")
        other = {**CONFIG, "include": ["**/*.rst"]}

        await _sync(connector, stored_state=_state("sha-1", config=other))

        assert connector.listed == 1

    async def test_full_mode_never_stops_early(self) -> None:
        connector = _Connector(files=["a.md"], version="sha-1")

        await _sync(connector, mode="full", stored_state=_state("sha-1", mode="full"))

        assert connector.listed == 1

    async def test_a_run_with_a_failed_file_records_no_state(self) -> None:
        """Otherwise the next run would stop early and never retry that file."""
        connector = _Connector(files=["a.md"], version="sha-2")

        run = await _sync(
            connector, stored_state=_state("sha-1"), ingest_status=IngestionStatus.ERROR
        )

        assert run.answer["status"] == "error"
        assert run.stored_state is None

    async def test_a_connector_with_no_version_always_lists_and_stores_nothing(self) -> None:
        connector = _Connector(files=["a.md"], version=None)

        run = await _sync(connector)

        assert connector.listed == 1
        assert run.stored_state is None

    async def test_the_connector_is_handed_the_last_clean_runs_version(self) -> None:
        """What a change feed asks "what changed since" - SharePoint's delta link."""
        connector = _Connector(files=["a.md"], version="sha-1")

        await _sync(connector, stored_state=_state("sha-1"))

        assert connector.previous == ["sha-1"]

    async def test_a_version_stored_under_another_configuration_is_not_handed_on(self) -> None:
        """A feed position read for another folder would vouch for the wrong files."""
        connector = _Connector(files=["a.md"], version="sha-1")
        other = {**CONFIG, "include": ["**/*.rst"]}

        await _sync(connector, stored_state=_state("sha-1", config=other))
        await _sync(connector)

        assert connector.previous == [None, None]

    async def test_the_connector_is_closed_whichever_way_the_sync_went(self) -> None:
        ok = _Connector(files=["a.md"])
        broken = _Connector(files=[], listing_error=RuntimeError("boom"))

        await _sync(ok)
        await _sync(broken)

        assert (ok.closed, broken.closed) == (1, 1)


class TestAFileThatFailsBeforeItIsReadSaysWhy:
    async def test_our_own_refusal_is_named_with_the_file_it_was_about(self) -> None:
        refusal = BadRequestError(message="big.pdf is larger than the 5 MB a synced file may be.")
        run = await _sync(_Connector(files=["big.pdf"], fetch_error=refusal))

        summary = run.complete.await_args.kwargs["error_message"]
        assert summary == (
            "1 files failed. big.pdf: big.pdf is larger than the 5 MB a synced file may be."
        )

    async def test_a_foreign_exception_names_only_its_type(self) -> None:
        run = await _sync(
            _Connector(files=["a.md"], fetch_error=KeyError("https://x?token=s3cret"))
        )

        summary = run.complete.await_args.kwargs["error_message"]
        assert summary.startswith(
            "1 files failed. a.md: The file could not be read from its source"
        )
        assert "s3cret" not in summary
        assert "KeyError" in summary

    async def test_the_note_does_not_displace_the_incomplete_listing_note(self) -> None:
        run = await _sync(
            _Connector(files=["a.md"], fetch_error=BadRequestError(message="no"), complete=False)
        )

        summary = run.complete.await_args.kwargs["error_message"]
        assert summary.index("could not be listed completely") < summary.index("a.md:")


def _stored(
    *, revision: str | None, content: str = "contents of a.md", filename: str | None = None
) -> DocumentInfo:
    return DocumentInfo(
        document_id="vector-a",
        filename=filename or "",
        additional_info={
            "content_hash": hashlib.sha256(content.encode()).hexdigest(),
            "source_revision": revision or "",
        },
    )


class TestAFileTheSourceVouchesForIsNotDownloaded:
    async def test_the_stored_revision_skips_the_download(self) -> None:
        connector = _Connector(files=["a.md"], revisions={"a.md": "r1"})

        run = await _sync(connector, stored=_stored(revision="r1"))

        assert connector.downloaded == []
        run.ingest.assert_not_awaited()
        assert run.answer["skipped"] == 1

    async def test_a_new_revision_downloads_and_stores_the_file_again(self) -> None:
        connector = _Connector(files=["a.md"], revisions={"a.md": "r2"})

        run = await _sync(connector, stored=_stored(revision="r1", content="older text"))

        assert connector.downloaded == ["a.md"]
        assert run.ingest.await_args.kwargs["source_revision"] == "r2"

    async def test_a_full_run_downloads_whatever_the_revision(self) -> None:
        connector = _Connector(files=["a.md"], revisions={"a.md": "r1"})

        await _sync(connector, mode="full", stored=_stored(revision="r1"))

        assert connector.downloaded == ["a.md"]

    async def test_an_equal_revision_with_no_stored_document_is_downloaded(self) -> None:
        connector = _Connector(files=["a.md"], revisions={"a.md": "r1"})

        run = await _sync(connector)

        assert connector.downloaded == ["a.md"]
        assert run.ingest.await_args.kwargs["source_revision"] == "r1"

    async def test_a_file_with_no_revision_is_downloaded_and_ingested_with_none(self) -> None:
        connector = _Connector(files=["a.md"])

        run = await _sync(connector)

        assert connector.downloaded == ["a.md"]
        assert run.ingest.await_args.kwargs["source_revision"] == ""

    async def test_a_hash_skip_stores_the_new_revision(self) -> None:
        connector = _Connector(files=["a.md"], revisions={"a.md": "r2"})

        run = await _sync(connector, stored=_stored(revision="r1"))

        assert connector.downloaded == ["a.md"]
        run.ingest.assert_not_awaited()
        run.vector_store.set_source_revision.assert_awaited_once()
        kwargs = run.vector_store.set_source_revision.await_args.kwargs
        assert (kwargs["document_id"], kwargs["revision"]) == ("vector-a", "r2")

    async def test_a_hash_skip_with_no_revision_stores_nothing(self) -> None:
        connector = _Connector(files=["a.md"])

        run = await _sync(connector, stored=_stored(revision=None))

        assert connector.downloaded == ["a.md"]
        run.vector_store.set_source_revision.assert_not_awaited()


class TestASkippedFileShowsItsCurrentName:
    async def test_a_revision_skip_hands_over_the_name_by_stored_id(self) -> None:
        connector = _Connector(files=["renamed.md"], revisions={"renamed.md": "r1"})

        run = await _sync(connector, stored=_stored(revision="r1"))

        assert connector.downloaded == []
        assert run.documents.refresh_names.await_args.kwargs["names"] == {"vector-a": "renamed.md"}
        assert run.documents.refresh_names.await_args.kwargs["sync_source_id"] == SOURCE_ID

    async def test_a_hash_skip_hands_over_the_name_too(self) -> None:
        connector = _Connector(files=["a.md"])

        run = await _sync(connector, stored=_stored(revision=None))

        assert run.documents.refresh_names.await_args.kwargs["names"] == {"vector-a": "a.md"}

    async def test_a_file_that_was_ingested_is_not_renamed_by_the_refresh(self) -> None:
        connector = _Connector(files=["a.md"], revisions={"a.md": "r2"})

        run = await _sync(connector, stored=_stored(revision="r1", content="older text"))

        assert run.documents.refresh_names.await_args.kwargs["names"] == {}


class TestABadRemoteNameDoesNotFailTheSync:
    async def test_a_row_rename_the_database_refuses_leaves_the_run_done(self) -> None:
        """Postgres text refuses a NUL byte; a name is cosmetic, the run is not."""
        connector = _Connector(files=["a\x00b.md"], revisions={"a\x00b.md": "r1"})

        run = await _sync(
            connector,
            stored=_stored(revision="r1"),
            row_rename_error=RuntimeError("invalid byte sequence 0x00"),
        )

        assert run.answer["status"] == "done"
        assert (run.answer["skipped"], run.answer["failed"]) == (1, 0)
        assert run.complete.await_args.kwargs["status"] == "done"
        assert run.after.await_args.kwargs["error"] is None

    async def test_a_new_file_whose_name_cannot_be_stored_fails_alone(self) -> None:
        """The note naming it reaches `sync_logs`, whose text column refuses a NUL too."""
        run = await _sync(_Connector(files=["a\x00b.md", "c.md"]))

        assert (run.answer["failed"], run.answer["ingested"]) == (1, 1)
        summary = run.complete.await_args.kwargs["error_message"]
        assert summary.startswith("1 files failed. ab.md: ")
        assert "\x00" not in run.after.await_args.kwargs["error"]


class TestACancelledRunStops:
    async def test_a_cancel_between_files_stops_and_stays_cancelled(self) -> None:
        connector = _Connector(files=["a.md", "b.md", "c.md"], version="sha-2")

        run = await _sync(connector, stored_state=_state("sha-1"), cancelled_after=1)

        # What was ingested stays; the rest is not fetched.
        assert run.ingest.await_count == 1
        assert connector.downloaded == ["a.md"]
        assert run.answer["status"] == "cancelled"
        assert run.answer["ingested"] == 1
        written = run.complete.await_args.kwargs
        assert (written["status"], written["expected_status"]) == ("cancelled", "cancelled")
        assert written["ingested"] == 1
        # A partial listing is no evidence anything went upstream.
        run.documents.unlisted_by_source.assert_not_awaited()
        # The source keeps its last finished result and stores no state.
        run.after.assert_not_awaited()
        run.notifications.sync_failed.assert_not_awaited()

    async def test_a_cancel_that_lands_during_the_final_write_is_kept(self) -> None:
        """The compare-and-set finds the log no longer running, and it was a cancel."""
        run = await _sync(
            _Connector(files=["a.md"]),
            complete_effect=[None, None],
            cancel_checks=[False, False, True],
        )

        calls = [c.kwargs for c in run.complete.await_args_list]
        assert [(c["status"], c["expected_status"]) for c in calls] == [
            ("done", "running"),
            ("cancelled", "cancelled"),
        ]
        run.after.assert_not_awaited()
        assert run.answer["status"] == "cancelled"

    async def test_an_uncancelled_run_completes_as_before(self) -> None:
        run = await _sync(
            _Connector(files=["a.md", "b.md"]), complete_effect=[MagicMock(started_at=None)]
        )

        assert run.ingest.await_count == 2
        assert run.complete.await_args.kwargs["status"] == "done"
        run.after.assert_awaited_once()


class TestACancelIsTakenForWhatItIs:
    async def test_a_log_settled_by_another_writer_is_left_as_it_is(self) -> None:
        """`None` from the compare-and-set is not proof of a cancel."""
        run = await _sync(
            _Connector(files=["a.md"]), complete_effect=[None], cancel_checks=[False] * 3
        )

        assert run.complete.await_count == 1
        run.after.assert_not_awaited()
        assert run.answer["status"] == "skipped"

    async def test_a_cancel_after_the_last_file_still_skips_the_removal_pass(self) -> None:
        run = await _sync(_Connector(files=["a.md"]), cancel_checks=[False, True])

        assert run.ingest.await_count == 1
        run.documents.unlisted_by_source.assert_not_awaited()
        assert run.answer["status"] == "cancelled"

    async def test_a_queued_run_cancelled_before_it_starts_does_nothing(self) -> None:
        """Not even a paused source's refusal: no notification, no source status."""
        connector = _Connector(files=["a.md"])

        run = await _sync(connector, queued_status="cancelled", active=False)

        assert run.answer["status"] == "cancelled"
        assert connector.listed == 0
        run.notifications.sync_failed.assert_not_awaited()
        run.after.assert_not_awaited()
        run.complete.assert_not_awaited()


class TestAnOutcomeThatCannotBeRecordedStillClosesTheLog:
    async def test_a_failed_final_write_leaves_the_log_error_not_running(self) -> None:
        """The job then returns, so nothing else would settle a log left running."""
        run = await _sync(
            _Connector(files=["a.md"]), complete_effect=[RuntimeError("deadlock"), None]
        )

        last = run.complete.await_args
        assert last.kwargs["status"] == "error"
        assert last.kwargs["error_message"] == "This sync's outcome could not be recorded."


class TestAFileIsIndexedUnderTheNameItsSourceGivesIt:
    async def test_the_ingest_is_told_the_name_the_source_reports(self) -> None:
        run = await _sync(_Connector(files=["a.md"]))

        assert run.ingest.await_args.kwargs["display_name"] == "a.md"

    async def test_a_revision_skip_renames_the_chunks_when_the_name_moved(self) -> None:
        connector = _Connector(files=["renamed.md"], revisions={"renamed.md": "r1"})

        run = await _sync(connector, stored=_stored(revision="r1", filename="old.md"))

        assert connector.downloaded == []
        run.vector_store.set_filenames.assert_awaited_once()
        assert run.vector_store.set_filenames.await_args.kwargs["names"] == {
            "vector-a": "renamed.md"
        }

    async def test_a_hash_skip_renames_the_chunks_too(self) -> None:
        run = await _sync(
            _Connector(files=["a.md"]), stored=_stored(revision=None, filename="old.md")
        )

        assert run.vector_store.set_filenames.await_args.kwargs["names"] == {"vector-a": "a.md"}

    async def test_every_skipped_file_is_renamed_in_one_update(self) -> None:
        files = ["a.md", "b.md", "c.md"]
        connector = _Connector(files=files, revisions=dict.fromkeys(files, "r1"))

        run = await _sync(connector, stored=_stored(revision="r1", filename="old.md"))

        assert run.answer["skipped"] == 3
        run.vector_store.set_filenames.assert_awaited_once()

    async def test_a_name_longer_than_the_column_is_left_off_the_chunks(self) -> None:
        long_name = "x" * 256 + ".md"
        connector = _Connector(files=[long_name], revisions={long_name: "r1"})

        run = await _sync(connector, stored=_stored(revision="r1", filename="old.md"))

        assert run.answer["skipped"] == 1
        run.vector_store.set_filenames.assert_not_awaited()

    async def test_a_file_that_was_ingested_is_not_renamed_separately(self) -> None:
        connector = _Connector(files=["a.md"], revisions={"a.md": "r2"})

        run = await _sync(
            connector, stored=_stored(revision="r1", content="older text", filename="old.md")
        )

        run.vector_store.set_filenames.assert_not_awaited()

    async def test_a_failed_rename_changes_nothing_the_run_reports(self) -> None:
        connector = _Connector(files=["a.md"], revisions={"a.md": "r1"})
        run = await _sync(
            connector,
            stored=_stored(revision="r1", filename="old.md"),
            rename_error=RuntimeError("lock timeout on a.md"),
        )

        assert run.answer["status"] == "done"
        assert (run.answer["skipped"], run.answer["failed"]) == (1, 0)
        assert run.complete.await_args.kwargs["error_message"] is None
        run.notifications.sync_failed.assert_not_awaited()


class TestWhatADeadRunLeftIsSettledFirst:
    async def test_vectors_nothing_tracks_are_cleared_and_the_file_ingested_again(self) -> None:
        """Codex on #1867: the vectors were stored, the row never learned their id.
        Left alone the next run skipped the file by its hash, and removing it later
        had no id to delete by."""
        stale = _row("a.md")
        store = _Store(at={f"{ROOT}a.md": ["orphan"]})

        run = await _sync(_Connector(files=["a.md"]), stale=[stale], store=store)

        assert store.removed == ["orphan"]
        assert run.forgotten == [str(stale.id)]
        assert run.answer["ingested"] == 1
        assert run.stored_state == _state("sha-2")

    async def test_vectors_a_row_tracks_are_kept_and_only_the_stale_row_goes(self) -> None:
        """A run that died before it stored anything left the old document in place."""
        stale = _row("a.md")
        store = _Store(at={f"{ROOT}a.md": ["live"]})

        run = await _sync(_Connector(files=["a.md"]), stale=[stale], store=store, tracked={"live"})

        assert store.removed == []
        assert run.forgotten == [str(stale.id)]

    async def test_a_row_whose_vectors_the_dead_run_replaced_goes_with_it(self) -> None:
        """Died after replacing the old document and before settling: the old row
        names vectors that are gone, and would otherwise count the file twice."""
        stale = _row("a.md")
        replaced = _row("a.md", vector_id="old", status=DocumentStatus.DONE)
        store = _Store(at={f"{ROOT}a.md": ["new"]})

        run = await _sync(
            _Connector(files=["a.md"]), stale=[stale], settled=[replaced], store=store
        )

        assert store.removed == ["new"]
        assert run.forgotten == [str(stale.id), str(replaced.id)]
        run.documents.add_claims.assert_not_awaited()

    @pytest.mark.security
    async def test_a_row_filed_under_another_base_is_not_taken_for_gone(self) -> None:
        """The address was read in the base this run writes for, so a row filed
        under another base - the one the sync resolved to before a base was
        created or deleted - is missing from it whether or not its vectors are
        there. Forgetting it would leave them searchable with nothing tracking
        them (#2537)."""
        stale = _row("a.md")
        elsewhere = _row(
            "a.md", vector_id="old", status=DocumentStatus.DONE, knowledge_base_id=uuid.uuid4()
        )

        run = await _sync(
            _Connector(files=["a.md"]),
            stale=[stale],
            settled=[elsewhere],
            store=_Store(at={f"{ROOT}a.md": ["new"]}),
        )

        assert str(elsewhere.id) not in run.forgotten

    async def test_another_sources_claim_on_a_dropped_row_moves_to_the_new_one(self) -> None:
        """The other source lists the address too. Dropped with the dead row, its
        claim would leave the document this run ingests again to this source
        alone, and this source dropping it later would remove it (#1879)."""
        other = uuid.uuid4()
        stale = _row("a.md")
        replaced = _row("a.md", vector_id="old", status=DocumentStatus.DONE)

        run = await _sync(
            _Connector(files=["a.md"]),
            stale=[stale],
            settled=[replaced],
            store=_Store(at={f"{ROOT}a.md": ["new"]}),
            claimants={other, SOURCE_ID},
        )

        run.documents.claimants.assert_awaited_once_with([str(replaced.id)])
        # With the settlement, whose placement locks what a claim may not wait behind.
        assert run.documents.complete_ingestion.await_args.kwargs["claimed_by"] == {other}

    @pytest.mark.parametrize(
        "store",
        [
            _Store(at={f"{ROOT}a.md": ["orphan"]}, refuses={"orphan"}),
            _Store(lookup_error=RuntimeError("store unavailable")),
        ],
        ids=["a vector delete refused", "the lookup failed"],
    )
    async def test_a_row_that_could_not_be_settled_is_kept_and_fails_the_run(
        self, store: _Store
    ) -> None:
        """Never dropped unread: failed, the run records no state and the next retries."""
        stale = _row("a.md")

        run = await _sync(
            _Connector(files=[], version="sha-1"),
            stale=[stale],
            store=store,
            stored_state=_state("sha-0"),
        )

        assert run.forgotten == []
        assert run.answer["status"] == "error"
        assert run.stored_state is None
        assert "left half-ingested" in run.complete.await_args.kwargs["error_message"]

    async def test_a_stale_row_keeps_an_unchanged_source_from_stopping_early(self) -> None:
        connector = _Connector(files=["a.md"], version="sha-1")

        run = await _sync(connector, stored_state=_state("sha-1"), stale=[_row("a.md")])

        assert connector.listed == 1
        assert run.answer["ingested"] == 1


@pytest.mark.security
async def test_a_replaced_same_named_target_is_not_ingested():
    connector = _Connector(files=["a.md"])
    run = await _sync(connector, queued_target=uuid.uuid4())
    assert run.answer["status"] == "error"
    assert "target changed" in run.answer["message"]
    assert connector.listed == 0
    run.ingest.assert_not_awaited()


async def test_retargeting_while_waiting_for_the_name_lock_refuses_the_admitted_attempt():
    connector = _Connector(files=["a.md"])
    run = await _sync(connector, refreshed_target=uuid.uuid4())
    assert run.answer["status"] == "error"
    assert "changed before this sync started" in run.answer["message"]
    assert connector.listed == 0
    run.ingest.assert_not_awaited()
    assert run.after.await_args.kwargs["expected_knowledge_base_id"] == KB_ID


async def test_a_deleted_queued_target_cannot_restore_detached_source_status() -> None:
    connector = _Connector(files=["a.md"])
    run = await _sync(connector, queued_target=None)
    assert run.answer["status"] == "error"
    assert connector.listed == 0
    run.ingest.assert_not_awaited()
    run.after.assert_not_awaited()
    run.complete.assert_awaited_once()


class TestARefusedCredentialIsRecordedOnTheSource:
    REFUSED = SourceCredentialRefused("The service refused the credential.")
    SECRET = uuid.uuid4()
    GENERATION = uuid.uuid4()

    async def _refused(self, connector: _Connector, **kwargs: Any) -> _Run:
        return await _sync(
            connector,
            secret_id=self.SECRET,
            generations=(self.GENERATION, self.GENERATION),
            **kwargs,
        )

    @pytest.mark.parametrize("where", ["version", "listing", "fetch"])
    async def test_a_refusal_anywhere_in_the_run_sets_the_flag_and_removes_nothing(
        self, where: str
    ) -> None:
        connector = _Connector(
            files=["a.md"],
            version_error=self.REFUSED if where == "version" else None,
            listing_error=self.REFUSED if where == "listing" else None,
            fetch_error=self.REFUSED if where == "fetch" else None,
        )

        run = await self._refused(connector)

        assert run.after.await_args.kwargs["credential_refused"] is True
        assert run.after.await_args.kwargs["status"] == "error"
        assert run.store.removed == []
        run.documents.unlisted_by_source.assert_not_called()

    async def test_a_run_that_authenticated_clears_it(self) -> None:
        run = await self._refused(_Connector(files=["a.md"]))

        assert run.after.await_args.kwargs["credential_refused"] is False

    async def test_a_connector_that_never_authenticates_leaves_it_alone(self) -> None:
        run = await _sync(_Connector(files=["a.md"], version_error=RuntimeError("down")))

        assert run.after.await_args.kwargs["credential_refused"] is None

    async def test_a_paused_source_leaves_it_alone(self) -> None:
        run = await _sync(_Connector(files=["a.md"]), active=False)

        assert "credential_refused" not in run.after.await_args.kwargs

    async def test_a_credential_replaced_during_the_run_is_not_flagged_and_says_so(self) -> None:
        run = await _sync(
            _Connector(files=["a.md"], version_error=self.REFUSED),
            secret_id=self.SECRET,
            generations=(self.GENERATION, uuid.uuid4()),
        )

        assert run.after.await_args.kwargs["credential_refused"] is None
        assert "replaced while this sync ran" in run.complete.await_args.kwargs["error_message"]

    async def test_a_source_pointed_at_another_credential_during_the_run_is_not_flagged(
        self,
    ) -> None:
        run = await _sync(
            _Connector(files=["a.md"], version_error=self.REFUSED),
            secret_id=self.SECRET,
            generations=(self.GENERATION, self.GENERATION),
            rebound_to=uuid.uuid4(),
        )

        assert run.after.await_args.kwargs["credential_refused"] is None
        assert "replaced while this sync ran" in run.complete.await_args.kwargs["error_message"]

    async def test_a_failed_listing_does_not_clear_an_earlier_refusal(self) -> None:
        run = await self._refused(_Connector(files=["a.md"], listing_error=RuntimeError("down")))

        assert run.after.await_args.kwargs["credential_refused"] is None

    async def test_an_unchanged_run_still_counts_as_authenticated(self) -> None:
        state = SyncState(
            version="sha-2",
            fingerprint=sync_fingerprint(CONFIG, collection_name="docs", sync_mode="new_only"),
        ).model_dump()

        run = await self._refused(_Connector(files=["a.md"]), stored_state=state)

        assert run.after.await_args.kwargs["credential_refused"] is False

    async def test_the_reason_the_run_stopped_is_not_hidden_behind_file_failures(self) -> None:
        connector = _Connector(
            files=["a.md", "b.md", "c.md", "d.md"],
            fetch_errors={
                "a.md": RuntimeError("one"),
                "b.md": RuntimeError("two"),
                "c.md": RuntimeError("three"),
                "d.md": self.REFUSED,
            },
        )

        run = await self._refused(connector)

        assert self.REFUSED.message in run.complete.await_args.kwargs["error_message"]


class TestASourceThatChangedUnderTheRunStopsOnce:
    CHANGED = SourceChangedDuringSync(message="The source changed while it was read.")

    async def test_the_first_such_failure_ends_the_run_and_removes_nothing(self) -> None:
        connector = _Connector(files=["a.md", "b.md", "c.md"], fetch_error=self.CHANGED)

        run = await _sync(connector)

        assert connector.downloaded == ["a.md"]
        assert run.after.await_args.kwargs["status"] == "error"
        assert run.store.removed == []
        run.documents.unlisted_by_source.assert_not_called()
        message = run.complete.await_args.kwargs["error_message"]
        assert message.count(self.CHANGED.message) == 1
