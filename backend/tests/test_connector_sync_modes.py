"""What `sync_mode` means when the files come from a connector.

#990. It meant nothing. `_run_source_sync` listed, downloaded and ingested every
file a connector answered with, and the mode reached exactly one argument -
`ingest_file`'s `replace` - while `ingest_file` itself never skips anything. So
on the default `new_only` the previous document was neither found nor deleted and
a *second copy* was inserted on every run: a nightly sync of a folder was a
seventh copy of every chunk by the end of the week, all of them ranked against
each other in every search, each one paid for in embeddings.

`sync_local_flow` in the same module had implemented the modes properly the whole
time. These are therefore written as *comparisons between the two flows* wherever
they can be: one `sync_mode` column feeds both, so a mode that means one thing
for a directory on the server and another for a Drive folder is the defect
whatever either one does in isolation.

`existing_document` is left real, because it is the thing being relied on - it
reads the collection's own listing and answers a precedence (#548). What the
tests control is the listing.
"""

import hashlib
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.db.vector_tables import VectorScope
from app.services.rag.connectors import RemoteFile, RemoteListing
from app.services.rag.ingestion import StoredDocument
from app.services.rag.models import IngestionStatus
from app.services.rag.vectorstore import BaseVectorStore
from app.worker.tasks import rag_tasks

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("sole_source_run")]

BODY = b"the handbook, unchanged since last night"
BODY_HASH = hashlib.sha256(BODY).hexdigest()
SOURCE_PATH = "gdrive://file-1"
KB_ID = uuid.uuid4()
ROW_ID = uuid.uuid4()
IMAGE_MODEL = "openai:gpt-4o-mini"
EMBEDDING_MODEL = "openai:text-embedding-3-small"


def _stored(*, content_hash: str, source_path: str = SOURCE_PATH) -> MagicMock:
    """One row of a collection's document listing, as the store answers it."""
    return MagicMock(
        id="vector-doc-1",
        document_id="vector-doc-1",
        filename="handbook.md",
        additional_info={"source_path": source_path, "content_hash": content_hash},
    )


def _result(*, replaced: str | None = None) -> MagicMock:
    """What `ingest_file` answers.

    Never a bare mock: the flow reads `replaced_document_id` to tell an update
    from a first ingestion, and `status` to decide whether the document it just
    recorded succeeded - both of which a mock answers truthily.
    """
    return MagicMock(
        status=IngestionStatus.DONE,
        document_id="vector-doc-new",
        chunk_count=3,
        replaced_document_id=replaced,
        error_message=None,
        model_unusable=False,
        warnings=None,
    )


def _connector(*, written: bytes = BODY) -> MagicMock:
    """A connector answering one file, whose download writes real bytes.

    Real bytes because the flow hashes what landed on disk - a stand-in that
    wrote nothing would make the comparison this is about vacuous.
    """

    async def download(remote_file: RemoteFile, dest_dir: Path, **_: Any) -> Path:
        dest = dest_dir / remote_file.name
        dest.write_bytes(written)
        return dest

    return MagicMock(
        list_files=AsyncMock(
            return_value=RemoteListing(
                files=[RemoteFile(id="file-1", name="handbook.md", source_path=SOURCE_PATH)]
            )
        ),
        download_file=AsyncMock(side_effect=download),
        # What Drive inherits from the base: no version to stop early on.
        remote_version=AsyncMock(return_value=None),
        aclose=AsyncMock(),
    )


@asynccontextmanager
async def _syncing(
    *,
    mode: str,
    listing: list[MagicMock],
    connector: MagicMock,
    replaced: str | None = None,
    connection_id: uuid.UUID | None = None,
    creator: uuid.UUID | None = None,
    legacy: bool = False,
) -> Any:
    """The connector flow with its store, database and ingest replaced.

    `IngestionService` stays real: `existing_document` is what decides whether a
    file is skipped, so a stand-in service would be a test of the stand-in.
    """
    store = MagicMock()
    store.get_documents = AsyncMock(return_value=listing)
    store.find_existing_document = BaseVectorStore.find_existing_document.__get__(store)

    source = MagicMock(
        created_by_user_id=creator,
        legacy_account_binding=legacy,
        connector_type="gdrive",
        config={
            "folder_id": "abc",
            **({"connection_id": str(connection_id)} if connection_id else {}),
        },
        collection_name="docs",
        sync_mode=mode,
        organization_id=uuid.uuid4(),
        secret_id=None,
    )
    source.knowledge_base_id = KB_ID
    sources = MagicMock(
        get_source=AsyncMock(return_value=source),
        update_after_sync=AsyncMock(),
        open_sync_log=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
    )
    ingest = AsyncMock(return_value=_result(replaced=replaced))
    documents = MagicMock(
        create_document=AsyncMock(return_value=MagicMock(id=ROW_ID)),
        complete_ingestion=AsyncMock(),
        fail_ingestion=AsyncMock(),
        unlisted_by_source=AsyncMock(return_value=[]),
        stale_for_source=AsyncMock(return_value=[]),
        claim_listed=AsyncMock(),
        refresh_names=AsyncMock(),
    )

    @asynccontextmanager
    async def _db() -> Any:
        yield MagicMock(execute=AsyncMock(), refresh=AsyncMock(), rollback=AsyncMock())

    with (
        patch.object(rag_tasks, "VectorStore", return_value=store),
        patch.object(rag_tasks, "EmbeddingService", new=MagicMock()),
        patch.object(rag_tasks, "get_worker_db_context", new=_db),
        patch.object(rag_tasks, "_record_embedding_spend", new=AsyncMock()),
        patch.object(rag_tasks, "assert_organization_within_budget", new=AsyncMock()),
        patch.object(rag_tasks, "SyncSourceService", return_value=sources),
        patch.object(
            rag_tasks.sync_log_repo,
            "get_by_id",
            new=AsyncMock(
                return_value=MagicMock(
                    collection_name=source.collection_name,
                    organization_id=source.organization_id,
                    knowledge_base_id=KB_ID,
                    status="running",
                )
            ),
        ),
        patch.object(
            rag_tasks,
            "_source_knowledge_base",
            new=AsyncMock(
                return_value=MagicMock(
                    id=KB_ID,
                    ingestion_config={},
                    embedding_model=EMBEDDING_MODEL,
                    archived_at=None,
                )
            ),
        ),
        patch.object(rag_tasks, "IngestionConfigService") as config_service,
        patch.object(rag_tasks.IngestionService, "ingest_file", new=ingest),
        patch.dict(rag_tasks.CONNECTOR_REGISTRY, {"gdrive": lambda: connector}),
        patch("app.services.rag_sync.RAGSyncService", return_value=MagicMock()),
        patch("app.services.rag_document.RAGDocumentService", return_value=documents),
    ):
        config_service.return_value.build_processor = AsyncMock(return_value=MagicMock())
        config_service.return_value.resolved_image_model = AsyncMock(return_value=IMAGE_MODEL)
        yield ingest, documents


async def _sync(
    *,
    mode: str,
    listing: list[MagicMock],
    connector: MagicMock,
    replaced: str | None = None,
) -> Any:
    async with _syncing(mode=mode, listing=listing, connector=connector, replaced=replaced) as (
        ingest,
        documents,
    ):
        answer = await rag_tasks._run_source_sync(str(uuid.uuid4()), sync_log_id=str(uuid.uuid4()))
    return answer, ingest, documents


class TestWhichKnowledgeBaseOwnsTheCollection:
    """`_source_knowledge_base` decides two things at once: which parser settings a
    sync reads documents with, and which knowledge base its documents are filed
    under. Getting it wrong is invisible both times - so it is the base the source
    records, never one resolved again from its name (#2551)."""

    @staticmethod
    def _source(*, knowledge_base_id: uuid.UUID | None, collection_name: str | None = "docs"):
        return MagicMock(knowledge_base_id=knowledge_base_id, collection_name=collection_name)

    @staticmethod
    def _by_id(kb: MagicMock | None) -> Any:
        return patch.object(
            rag_tasks.knowledge_base_repo, "get_by_id", new=AsyncMock(return_value=kb)
        )

    async def test_the_base_the_source_records_is_found(self):
        kb = MagicMock(id=uuid.uuid4(), collection_name="docs")

        with (
            self._by_id(kb) as get,
            patch.object(
                rag_tasks.knowledge_base_repo, "list_by_collection_name", new=AsyncMock()
            ) as by_name,
        ):
            found = await rag_tasks._source_knowledge_base(
                MagicMock(), self._source(knowledge_base_id=kb.id)
            )

        assert found is kb
        assert get.await_args.args[1] == kb.id
        by_name.assert_not_awaited()

    @pytest.mark.security
    async def test_a_source_with_no_base_gets_none_whoever_holds_its_name(self):
        """A source detached from a deleted base, or one the upgrade could not
        attribute: no base by its name inherits it."""
        with self._by_id(MagicMock()) as get:
            found = await rag_tasks._source_knowledge_base(
                MagicMock(), self._source(knowledge_base_id=None)
            )

        assert found is None
        get.assert_not_awaited()

    async def test_a_source_with_no_collection_asks_nothing(self):
        with self._by_id(MagicMock()) as get:
            found = await rag_tasks._source_knowledge_base(
                MagicMock(), self._source(knowledge_base_id=uuid.uuid4(), collection_name=None)
            )

        assert found is None
        get.assert_not_awaited()

    @pytest.mark.parametrize("kb", [None, MagicMock(collection_name="elsewhere")])
    async def test_a_base_gone_or_on_another_collection_is_none(self, kb: MagicMock | None):
        with self._by_id(kb):
            found = await rag_tasks._source_knowledge_base(
                MagicMock(), self._source(knowledge_base_id=uuid.uuid4())
            )

        assert found is None


class TestAnIngestAlwaysReplaces:
    """The half of #990 that produced the duplicates.

    `replace=(sync_mode == "full")` meant the two commonest modes told
    `ingest_file` not to look for what it was about to insert beside.
    """

    @pytest.mark.parametrize("mode", ["full", "new_only", "update_only"])
    async def test_whatever_the_mode_a_file_that_is_ingested_replaces_its_document(self, mode: str):
        # A listing whose hash differs, so every mode reaches the ingest: what is
        # under test is the argument it is reached with, not whether it is.
        answer, ingest, _ = await _sync(
            mode=mode,
            listing=[_stored(content_hash="a-different-file-entirely")],
            connector=_connector(),
            replaced="vector-doc-1",
        )

        assert answer["updated"] == 1
        assert ingest.await_args.kwargs["replace"] is True


class TestAScheduledRun:
    async def test_it_opens_its_own_log_and_queues_no_second_sync(self):
        """Codex on #2248: `trigger_sync` queued another job behind the running one."""
        async with _syncing(mode="full", listing=[], connector=_connector(), replaced=None) as _:
            sources = rag_tasks.SyncSourceService.return_value  # ty: ignore[unresolved-attribute]
            await rag_tasks._run_source_sync(str(uuid.uuid4()), sync_log_id=None)

        sources.open_sync_log.assert_awaited_once()
        assert sources.open_sync_log.await_args.kwargs == {"collection_name": "docs"}
        sources.trigger_sync.assert_not_called()


class TestWhatASyncSpent:
    @pytest.mark.parametrize("given", [True, False], ids=["manual", "scheduled"])
    async def test_it_is_booked_against_the_log_of_that_sync(self, given: bool):
        log_id = str(uuid.uuid4())
        async with _syncing(mode="full", listing=[], connector=_connector(), replaced=None) as _:
            sources = rag_tasks.SyncSourceService.return_value  # ty: ignore[unresolved-attribute]
            sources.open_sync_log = AsyncMock(return_value=MagicMock(id=uuid.UUID(log_id)))
            with patch.object(rag_tasks, "_record_embedding_spend", new=AsyncMock()) as spend:
                await rag_tasks._run_source_sync(
                    str(uuid.uuid4()), sync_log_id=log_id if given else None
                )

        assert spend.await_args.kwargs["sync_log_id"] == log_id


class TestAnUnchangedFile:
    async def test_it_is_skipped_rather_than_embedded_again(self):
        """The cost this exists to avoid. Before the fix a nightly sync
        re-embedded every unchanged file and inserted a second copy of it."""
        answer, ingest, documents = await _sync(
            mode="new_only",
            listing=[_stored(content_hash=BODY_HASH)],
            connector=_connector(),
        )

        ingest.assert_not_awaited()
        assert (answer["skipped"], answer["ingested"], answer["failed"]) == (1, 0, 0)
        # The source still lists it, so it claims the stored document whichever
        # source ingested it, and another source dropping it cannot remove it
        # from under this one (#1879).
        assert documents.claim_listed.await_args.kwargs["documents"] == {
            (SOURCE_PATH, "vector-doc-1")
        }


class TestWhatASourceClaims:
    """Whatever is stored at an address the source lists is the source's too,
    whichever source ingested it (#1879)."""

    @pytest.mark.parametrize("mode", ["full", "new_only", "update_only"])
    async def test_the_stored_document_is_claimed_in_every_mode(self, mode: str):
        _answer, _ingest, documents = await _sync(
            mode=mode,
            listing=[_stored(content_hash="a-different-file-entirely")],
            connector=_connector(),
        )

        assert documents.claim_listed.await_args.kwargs["documents"] == {
            (SOURCE_PATH, "vector-doc-1")
        }

    async def test_a_failed_download_still_claims_it(self):
        """The file is still listed, so it is still this source's: another source
        dropping it before this one's next try must not remove it."""
        connector = _connector()
        connector.download_file = AsyncMock(side_effect=RuntimeError("the link timed out"))

        answer, _ingest, documents = await _sync(
            mode="new_only", listing=[_stored(content_hash=BODY_HASH)], connector=connector
        )

        assert answer["failed"] == 1
        assert documents.claim_listed.await_args.kwargs["documents"] == {
            (SOURCE_PATH, "vector-doc-1")
        }

    async def test_a_file_nothing_stores_claims_nothing(self):
        _answer, _ingest, documents = await _sync(
            mode="new_only", listing=[], connector=_connector()
        )

        documents.claim_listed.assert_not_awaited()

    async def test_update_only_skips_it_too(self):
        answer, ingest, _ = await _sync(
            mode="update_only",
            listing=[_stored(content_hash=BODY_HASH)],
            connector=_connector(),
        )

        ingest.assert_not_awaited()
        assert answer["skipped"] == 1

    async def test_full_re_ingests_it_because_that_is_what_full_means(self):
        answer, ingest, _ = await _sync(
            mode="full",
            listing=[_stored(content_hash=BODY_HASH)],
            connector=_connector(),
            replaced="vector-doc-1",
        )

        ingest.assert_awaited_once()
        assert answer["updated"] == 1
        assert answer["skipped"] == 0


class TestAChangedFile:
    async def test_new_only_re_ingests_it(self):
        """Which is what `sync_local_flow` does with the same mode - the name
        says otherwise, and the two flows agreeing matters more than the name,
        because one column feeds both."""
        answer, ingest, _ = await _sync(
            mode="new_only",
            listing=[_stored(content_hash="what-it-was-yesterday")],
            connector=_connector(),
            replaced="vector-doc-1",
        )

        ingest.assert_awaited_once()
        assert answer["updated"] == 1
        assert answer["skipped"] == 0


class TestWhatTheSyncLogIsTold:
    """A replacement is an update. Every successful sync used to be reported as a
    first ingestion, with `updated` left at zero in the history - and the mode
    that replaces was unreachable before #990, so nothing had ever noticed."""

    async def test_a_replacement_counts_as_an_update_not_an_ingestion(self):
        answer, _, _docs = await _sync(
            mode="new_only",
            listing=[_stored(content_hash="what-it-was-yesterday")],
            connector=_connector(),
            replaced="vector-doc-1",
        )

        assert (answer["updated"], answer["ingested"]) == (1, 0)

    async def test_a_first_ingestion_counts_as_one(self):
        answer, _, _docs = await _sync(mode="new_only", listing=[], connector=_connector())

        assert (answer["updated"], answer["ingested"]) == (0, 1)


class TestAFileNeverSeenBefore:
    async def test_new_only_ingests_it(self):
        answer, ingest, _ = await _sync(mode="new_only", listing=[], connector=_connector())

        assert answer["ingested"] == 1
        assert ingest.await_args.kwargs["source_path"] == SOURCE_PATH

    async def test_update_only_skips_it_without_paying_for_the_download(self):
        """`update_only` means "do not add anything", so the answer is known
        before the bytes are fetched - and fetching them anyway is a transfer per
        new file in the folder, on every run."""
        connector = _connector()

        answer, ingest, _ = await _sync(mode="update_only", listing=[], connector=connector)

        connector.download_file.assert_not_awaited()
        ingest.assert_not_awaited()
        assert answer["skipped"] == 1


class TestWhatASyncedDocumentLeavesBehind:
    """A `rag_documents` row, which it did not before (#992).

    Without one a synced document was searchable and invisible: absent from the
    knowledge base's Documents tab, from a collection's `document_count`, and
    from delete - a file ingested from a Drive folder could be removed only by
    dropping the whole collection.
    """

    async def test_a_row_is_created_and_completed(self):
        answer, _, documents = await _sync(mode="new_only", listing=[], connector=_connector())

        assert answer["ingested"] == 1
        documents.create_document.assert_awaited_once()
        documents.complete_ingestion.assert_awaited_once()
        documents.fail_ingestion.assert_not_awaited()

    async def test_the_row_names_the_knowledge_base_that_owns_the_collection(self):
        """`GET /kb/{kb_id}/documents` reads `get_for_kb`, so a row without it is
        a document in the right collection and the wrong tab - which is to say no
        tab at all."""
        _, _, documents = await _sync(mode="new_only", listing=[], connector=_connector())

        created = documents.create_document.await_args.kwargs
        assert created["knowledge_base_id"] == KB_ID
        assert created["collection_name"] == "docs"
        assert created["filename"] == "handbook.md"
        assert created["filesize"] == len(BODY)
        assert created["filetype"] == "md"

    async def test_a_replacement_retires_the_row_it_superseded(self):
        """Otherwise the tab grows a row per sync the way the store grew a
        document per sync. `complete_ingestion` retires it, given the id."""
        _, _, documents = await _sync(
            mode="new_only",
            listing=[_stored(content_hash="what-it-was-yesterday")],
            connector=_connector(),
            replaced="vector-doc-1",
        )

        assert documents.complete_ingestion.await_args.kwargs["replaced_document_id"] == (
            "vector-doc-1"
        )

    async def test_a_skipped_file_creates_nothing(self):
        """It already has a row from the sync that ingested it. Creating another
        is the duplication this issue is about, arrived at from the other side."""
        _, _, documents = await _sync(
            mode="new_only",
            listing=[_stored(content_hash=BODY_HASH)],
            connector=_connector(),
        )

        documents.create_document.assert_not_awaited()

    async def test_the_row_is_opened_before_the_file_is_indexed(self):
        """The order that cannot leave the state this issue is about. Written
        after the ingest and failing, the row left a vector document stored and
        untracked - and the next `new_only` run matched its hash and skipped the
        file before reaching the write, so it stayed searchable, invisible and
        undeletable for good."""
        order: list[str] = []
        connector = _connector()
        async with _syncing(mode="new_only", listing=[], connector=connector) as (
            ingest,
            documents,
        ):
            documents.create_document = AsyncMock(
                side_effect=lambda **_: order.append("create") or MagicMock(id=ROW_ID)
            )
            ingest.side_effect = lambda **_: order.append("ingest") or _result()
            await rag_tasks._run_source_sync(str(uuid.uuid4()), sync_log_id=str(uuid.uuid4()))

        assert order == ["create", "ingest"]

    async def test_the_row_records_which_models_read_the_document(self):
        """An upload has carried both since it started tracking; a sync reported
        neither, so the documents page showed a synced file as parsed by nothing
        and embedded by nothing."""
        _, _, documents = await _sync(mode="new_only", listing=[], connector=_connector())

        created = documents.create_document.await_args.kwargs
        assert created["image_description_model"] == IMAGE_MODEL
        assert created["embedding_model"] == EMBEDDING_MODEL

    async def test_a_file_that_failed_to_parse_keeps_its_own_reason(self):
        """The count in the sync log said four of forty failed and nothing said
        which four, or why."""
        connector = _connector()
        async with _syncing(mode="new_only", listing=[], connector=connector, replaced=None) as (
            ingest,
            documents,
        ):
            ingest.return_value = MagicMock(
                status=IngestionStatus.ERROR,
                document_id=None,
                chunk_count=0,
                replaced_document_id=None,
                error_message="The parser gave up on page 4",
            )
            answer = await rag_tasks._run_source_sync(
                str(uuid.uuid4()), sync_log_id=str(uuid.uuid4())
            )

        assert answer["failed"] == 1 and answer["ingested"] == 0
        documents.create_document.assert_awaited_once()
        documents.fail_ingestion.assert_awaited_once()
        assert "page 4" in documents.fail_ingestion.await_args.args[1]
        documents.complete_ingestion.assert_not_awaited()

    async def test_an_exception_after_opening_the_row_still_fails_it(self):
        """`ingest_file` returning a failure and `ingest_file` *raising* are
        different code paths, and only the first used to settle the row - an
        exception (a connector timeout, an out-of-memory parse) left it
        `PROCESSING` for ever, with no per-file `INGESTION_FAILED` and no
        `fail_ingestion` call for the retry endpoint's own status check to
        find."""
        connector = _connector()
        async with _syncing(mode="new_only", listing=[], connector=connector) as (
            ingest,
            documents,
        ):
            ingest.side_effect = RuntimeError("the connector timed out mid-transfer")
            answer = await rag_tasks._run_source_sync(
                str(uuid.uuid4()), sync_log_id=str(uuid.uuid4())
            )

        assert answer["failed"] == 1 and answer["ingested"] == 0
        documents.create_document.assert_awaited_once()
        documents.fail_ingestion.assert_awaited_once_with(
            str(ROW_ID),
            "The document could not be ingested (RuntimeError) - retry the upload. "
            "The worker log has the full error.",
            attempt=1,
        )
        documents.complete_ingestion.assert_not_awaited()

    async def test_the_raised_reason_is_summarized_rather_than_stored_whole(self):
        """`rag_documents.error_message` is rendered to everyone who can see
        the collection, and a connector's own exception carries the endpoint
        it was talking to - with whatever its query string holds (#423). This
        settlement was the one stored failure still passing `str(e)`."""
        connector = _connector()
        async with _syncing(mode="new_only", listing=[], connector=connector) as (
            ingest,
            documents,
        ):
            ingest.side_effect = RuntimeError(
                "GET https://files.example.com/v1/download?token=s3cr3t failed: 403"
            )
            await rag_tasks._run_source_sync(str(uuid.uuid4()), sync_log_id=str(uuid.uuid4()))

        stored = documents.fail_ingestion.await_args.args[1]
        assert "s3cr3t" not in stored
        assert "files.example.com" not in stored
        assert stored.startswith("The document could not be ingested (RuntimeError)")


class TestAStoredDocumentWithNoHash:
    async def test_it_is_re_ingested_rather_than_assumed_current(self):
        """A document ingested before the hash was recorded, or by a path that
        did not record one. Skipping it would be a decision nothing later
        corrects; re-embedding it costs once."""
        answer, ingest, _ = await _sync(
            mode="new_only",
            listing=[_stored(content_hash="")],
            connector=_connector(),
            replaced="vector-doc-1",
        )

        assert answer["updated"] == 1
        assert ingest.await_args.kwargs["replace"] is True


class TestAListingTheStoreCannotAnswer:
    async def test_a_failed_lookup_ingests_rather_than_skips(self):
        """`existing_document` answers "no match" when the store refuses, and
        that has to mean *ingest*: a failed query is not evidence a document is
        unchanged, and the sync that believed it would leave the collection
        stale with nothing said."""
        store_error = MagicMock()
        store_error.get_documents = AsyncMock(side_effect=RuntimeError("no such table"))
        store_error.find_existing_document = BaseVectorStore.find_existing_document.__get__(
            store_error
        )

        connector = _connector()
        source = MagicMock(
            connector_type="gdrive",
            config={"folder_id": "abc"},
            collection_name="docs",
            sync_mode="new_only",
            organization_id=uuid.uuid4(),
            secret_id=None,
        )
        source.knowledge_base_id = KB_ID
        sources = MagicMock(
            get_source=AsyncMock(return_value=source),
            update_after_sync=AsyncMock(),
            open_sync_log=AsyncMock(return_value=MagicMock(id=uuid.uuid4())),
        )
        ingest = AsyncMock(return_value=_result())

        @asynccontextmanager
        async def _db() -> Any:
            yield MagicMock(execute=AsyncMock(), refresh=AsyncMock(), rollback=AsyncMock())

        with (
            patch.object(rag_tasks, "VectorStore", return_value=store_error),
            patch.object(rag_tasks, "EmbeddingService", new=MagicMock()),
            patch.object(rag_tasks, "get_worker_db_context", new=_db),
            patch.object(rag_tasks, "_record_embedding_spend", new=AsyncMock()),
            patch.object(rag_tasks, "assert_organization_within_budget", new=AsyncMock()),
            patch.object(rag_tasks, "SyncSourceService", return_value=sources),
            patch.object(
                rag_tasks.sync_log_repo,
                "get_by_id",
                new=AsyncMock(
                    return_value=MagicMock(
                        collection_name=source.collection_name,
                        organization_id=source.organization_id,
                        knowledge_base_id=KB_ID,
                        status="running",
                    )
                ),
            ),
            patch.object(
                rag_tasks,
                "_source_knowledge_base",
                new=AsyncMock(
                    return_value=MagicMock(id=KB_ID, ingestion_config={}, archived_at=None)
                ),
            ),
            patch.object(rag_tasks, "IngestionConfigService") as config_service,
            patch.object(rag_tasks.IngestionService, "ingest_file", new=ingest),
            patch.dict(rag_tasks.CONNECTOR_REGISTRY, {"gdrive": lambda: connector}),
            patch("app.services.rag_sync.RAGSyncService", return_value=MagicMock()),
            patch(
                "app.services.rag_document.RAGDocumentService",
                return_value=MagicMock(
                    create_document=AsyncMock(return_value=MagicMock(id=ROW_ID)),
                    complete_ingestion=AsyncMock(),
                    fail_ingestion=AsyncMock(),
                    unlisted_by_source=AsyncMock(return_value=[]),
                    stale_for_source=AsyncMock(return_value=[]),
                ),
            ),
        ):
            config_service.return_value.build_processor = AsyncMock(return_value=MagicMock())
            config_service.return_value.resolved_image_model = AsyncMock(return_value=None)
            answer = await rag_tasks._run_source_sync(
                str(uuid.uuid4()), sync_log_id=str(uuid.uuid4())
            )

        assert answer["ingested"] == 1
        assert answer["skipped"] == 0


class TestADocumentDeletedWhileItSynced:
    """Its chunks are removed by the settlement, so the sync must not report it
    as ingested - a run whose every file went would read as a success (#2565)."""

    async def test_the_connector_sync_counts_it_as_nothing(self):
        async with _syncing(mode="full", listing=[], connector=_connector()) as (_, documents):
            documents.complete_ingestion = AsyncMock(return_value=False)
            documents.discard_untracked = AsyncMock()
            answer = await rag_tasks._run_source_sync(
                str(uuid.uuid4()), sync_log_id=str(uuid.uuid4())
            )

        documents.discard_untracked.assert_awaited_once()
        assert (answer["ingested"], answer["updated"], answer["failed"]) == (0, 0, 0)

    async def test_the_local_sync_counts_it_as_nothing(self, tmp_path: Path):
        (tmp_path / "handbook.md").write_text("body")

        async with TestTheLocalDirectorySync._syncing(result=_result()) as documents:
            documents.complete_ingestion = AsyncMock(return_value=False)
            documents.discard_untracked = AsyncMock()
            answer = await rag_tasks._run_sync(
                str(uuid.uuid4()), "local", "docs", "full", str(tmp_path)
            )

        documents.discard_untracked.assert_awaited_once()
        assert (answer["ingested"], answer["updated"], answer["failed"]) == (0, 0, 0)


class TestTheLocalDirectorySync:
    """The same two guarantees, on the flow that names a path on the server.

    One `sync_mode` column feeds both flows and both now write their rows the
    same way round - which is the point: the local sync kept the exposure #992
    removed from the connector path, and a file that failed to parse there left
    no row and no reason at all (#997).
    """

    @staticmethod
    @asynccontextmanager
    async def _syncing(
        *, result: MagicMock, cancelled_meanwhile: bool = False, writes: list[Any] | None = None
    ) -> Any:
        store = MagicMock(get_documents=AsyncMock(return_value=[]))
        documents = MagicMock(
            create_document=AsyncMock(return_value=MagicMock(id=ROW_ID)),
            complete_ingestion=AsyncMock(),
            fail_ingestion=AsyncMock(),
            unlisted_by_source=AsyncMock(return_value=[]),
            stale_for_source=AsyncMock(return_value=[]),
        )

        @asynccontextmanager
        async def _db() -> Any:
            yield MagicMock(execute=AsyncMock(), refresh=AsyncMock(), rollback=AsyncMock())

        async def _complete_sync(*args: Any, **kwargs: Any) -> MagicMock | None:
            if writes is not None:
                writes.append(kwargs)
            # `None`: the compare-and-set found the log cancelled meanwhile.
            return None if cancelled_meanwhile else MagicMock()

        with (
            patch.object(rag_tasks, "VectorStore", return_value=store),
            patch.object(rag_tasks, "EmbeddingService", new=MagicMock()),
            patch.object(rag_tasks, "get_worker_db_context", new=_db),
            patch.object(rag_tasks, "_record_embedding_spend", new=AsyncMock()),
            patch.object(rag_tasks, "IngestionConfigService") as config_service,
            patch.object(
                rag_tasks.IngestionService, "ingest_file", new=AsyncMock(return_value=result)
            ),
            patch(
                "app.services.rag_sync.RAGSyncService",
                # The loop asks whether the run was cancelled before each file,
                # so the stand-in has to answer awaitably and say it was not.
                return_value=MagicMock(
                    get_sync_log=AsyncMock(return_value=MagicMock(status="running")),
                    complete_sync=AsyncMock(side_effect=_complete_sync),
                ),
            ),
            patch("app.services.rag_document.RAGDocumentService", return_value=documents),
            patch.object(rag_tasks, "assert_organization_within_budget", new=AsyncMock()),
        ):
            config_service.return_value.build_processor = AsyncMock(return_value=MagicMock())
            config_service.return_value.resolved_image_model = AsyncMock(return_value=None)
            yield documents

    @pytest.mark.security
    async def test_it_stamps_the_rows_with_the_authorized_bases_scope(self, tmp_path: Path):
        """The route resolved and authorized a knowledge base and passes its id; the
        flow loads it and stamps every row with that base's scope and organization,
        rather than writing them untagged into an org-backed collection where normal
        reads would never see them (#1684), or unfiled where a same-named base of
        the same tenant would read them (#2537)."""
        org = uuid.uuid4()
        kb_id = uuid.uuid4()
        scope = VectorScope(tenant=org, knowledge_base_id=kb_id)
        kb = MagicMock(
            id=kb_id,
            organization_id=org,
            vector_scope=scope,
            ingestion_config={},
            embedding_model="text-embedding-3-small",
            archived_at=None,
        )
        (tmp_path / "handbook.md").write_text("body")

        captured: dict[str, Any] = {}

        @asynccontextmanager
        async def _ingestion(*, processor: Any, organization_id: Any, scope: Any) -> Any:
            captured["scope"] = scope
            captured["organization_id"] = organization_id
            yield MagicMock(
                ingest_file=AsyncMock(return_value=_result()),
                existing_document=AsyncMock(return_value=StoredDocument()),
            )

        async with self._syncing(result=_result()) as documents:
            with (
                patch.object(
                    rag_tasks.knowledge_base_repo, "get_by_id", new=AsyncMock(return_value=kb)
                ),
                patch.object(rag_tasks, "_ingestion_service", new=_ingestion),
            ):
                await rag_tasks._run_sync(
                    str(uuid.uuid4()), "local", "docs", "full", str(tmp_path), str(kb.id)
                )

        assert captured == {"scope": scope, "organization_id": org}
        created = documents.create_document.await_args.kwargs
        assert created["organization_id"] == org
        assert created["knowledge_base_id"] == kb.id

    @pytest.mark.parametrize("cancelled", [False, True], ids=["finished", "cancelled"])
    async def test_a_cancel_landing_at_the_end_is_reported_as_one(
        self, tmp_path: Path, cancelled: bool
    ):
        kb = MagicMock(
            id=uuid.uuid4(),
            archived_at=None,
            organization_id=uuid.uuid4(),
            vector_scope=VectorScope(tenant=None, knowledge_base_id=uuid.uuid4()),
            ingestion_config={},
            embedding_model="text-embedding-3-small",
        )
        (tmp_path / "handbook.md").write_text("body")

        @asynccontextmanager
        async def _ingestion(*, processor: Any, organization_id: Any, scope: Any) -> Any:
            yield MagicMock(
                ingest_file=AsyncMock(return_value=_result()),
                existing_document=AsyncMock(return_value=StoredDocument()),
            )

        writes: list[Any] = []
        async with self._syncing(result=_result(), cancelled_meanwhile=cancelled, writes=writes):
            with (
                patch.object(
                    rag_tasks.knowledge_base_repo, "get_by_id", new=AsyncMock(return_value=kb)
                ),
                patch.object(rag_tasks, "_ingestion_service", new=_ingestion),
            ):
                answer = await rag_tasks._run_sync(
                    str(uuid.uuid4()), "local", "docs", "full", str(tmp_path), str(kb.id)
                )

        assert answer["status"] == ("cancelled" if cancelled else "done")
        if cancelled:
            # The cancel keeps its status, and the log still counts what was done.
            assert writes[-1]["status"] == "cancelled"
            assert writes[-1]["expected_status"] == "cancelled"
            assert writes[-1]["ingested"] == 1
        else:
            assert len(writes) == 1

    @pytest.mark.security
    @pytest.mark.parametrize("log_write_fails", [False, True], ids=["settled", "retried"])
    async def test_a_base_deleted_while_the_job_waited_gets_nothing(
        self, tmp_path: Path, log_write_fails: bool
    ):
        """The job names the base the route authorized. Gone by the time it runs,
        it used to fall back to the deployment-wide scope and write the files there,
        unfiled and readable through any same-named app-scoped base (#2561). The
        log is settled in the job's own session, so a write that fails raises into
        a retry instead of returning with the log left `running`."""
        (tmp_path / "handbook.md").write_text("body")
        failure = RuntimeError("connection reset")
        sync_svc = MagicMock(
            complete_sync=AsyncMock(side_effect=failure if log_write_fails else None)
        )

        async with self._syncing(result=_result()) as documents:
            with (
                patch.object(
                    rag_tasks.knowledge_base_repo, "get_by_id", new=AsyncMock(return_value=None)
                ),
                patch("app.services.rag_sync.RAGSyncService", return_value=sync_svc),
            ):
                running = rag_tasks._run_sync(
                    "log-1", "local", "docs", "full", str(tmp_path), str(uuid.uuid4())
                )
                if log_write_fails:
                    with pytest.raises(RuntimeError):
                        await running
                else:
                    assert (await running)["status"] == "error"

        documents.create_document.assert_not_awaited()
        assert sync_svc.complete_sync.await_args.args == ("log-1",)
        assert sync_svc.complete_sync.await_args.kwargs["status"] == "error"

    async def test_a_file_that_failed_to_parse_keeps_its_own_reason(self, tmp_path: Path):
        (tmp_path / "handbook.md").write_text("body")
        failure = MagicMock(
            status=IngestionStatus.ERROR,
            document_id=None,
            chunk_count=0,
            replaced_document_id=None,
            error_message="The parser gave up on page 4",
        )

        async with self._syncing(result=failure) as documents:
            answer = await rag_tasks._run_sync(
                str(uuid.uuid4()), "local", "docs", "full", str(tmp_path)
            )

        assert answer["failed"] == 1
        documents.create_document.assert_awaited_once()
        assert "page 4" in documents.fail_ingestion.await_args.args[1]

    async def test_the_row_says_which_parser_read_the_document(self, tmp_path: Path):
        """The rows carried no configuration at all, so `parser` read `null` for
        every locally-synced file while the setting that chose it was right
        there."""
        (tmp_path / "handbook.md").write_text("body")

        async with self._syncing(result=_result()) as documents:
            await rag_tasks._run_sync(str(uuid.uuid4()), "local", "docs", "full", str(tmp_path))

        assert documents.create_document.await_args.kwargs["ingestion_config"] is not None


class TestBlockingWorkRunsOffTheLoop:
    """The worker's file walk, hash and stat go through `asyncio.to_thread`, so a
    large tree or file does not stall its event loop (#1100)."""

    async def test_the_file_hash_is_computed_off_the_worker_loop(self):
        """The skip path hashes the downloaded file; the probe records which
        thread ran the hash. On the loop thread it would fail - which is what a
        direct `_hash_file(...)` call, before the offload, did."""
        import threading

        loop_thread = threading.get_ident()
        seen: dict[str, int] = {}
        real = rag_tasks._hash_file

        def _probe(path: Path) -> str:
            seen["thread"] = threading.get_ident()
            return real(path)

        with patch.object(rag_tasks, "_hash_file", _probe):
            answer, ingest, _ = await _sync(
                mode="new_only",
                listing=[_stored(content_hash=BODY_HASH)],
                connector=_connector(),
            )

        assert answer["skipped"] == 1  # the hash path ran
        ingest.assert_not_awaited()
        assert seen["thread"] != loop_thread

    def test_hash_file_is_the_files_sha256(self, tmp_path: Path):
        path = tmp_path / "handbook.md"
        path.write_bytes(BODY)
        assert rag_tasks._hash_file(path) == BODY_HASH

    def test_walk_files_lists_non_hidden_files_recursively(self, tmp_path: Path):
        (tmp_path / "a.md").write_text("x")
        (tmp_path / ".hidden.md").write_text("x")
        nested = tmp_path / "sub"
        nested.mkdir()
        (nested / "b.md").write_text("x")

        names = sorted(f.name for f in rag_tasks._walk_files(tmp_path))

        assert names == ["a.md", "b.md"]  # recursive, no hidden files, no directories


class TestASyncLogPassedInIsNotLeftRunning:
    """`trigger_sync` creates the `SyncLog` before dispatching the flow and hands
    it that log's id; a flow that refuses before the log is ever read again -
    an unknown connector, or a source whose collection was cleared between
    `trigger_sync`'s check and this flow actually running - must complete that
    log as errored rather than leave it `running` forever with nothing left to
    ever finish it."""

    @staticmethod
    def _source(**overrides: Any) -> MagicMock:
        source = MagicMock(
            connector_type="gdrive", collection_name="docs", config={}, organization_id=uuid.uuid4()
        )
        for key, value in overrides.items():
            setattr(source, key, value)
        return source

    @staticmethod
    @asynccontextmanager
    async def _refusing(*, source: MagicMock) -> Any:
        source.knowledge_base_id = KB_ID
        sources = MagicMock(
            get_source=AsyncMock(return_value=source), update_after_sync=AsyncMock()
        )
        sync_svc = MagicMock(complete_sync=AsyncMock())

        @asynccontextmanager
        async def _db() -> Any:
            yield MagicMock(execute=AsyncMock(), refresh=AsyncMock(), rollback=AsyncMock())

        with (
            patch.object(rag_tasks, "get_worker_db_context", new=_db),
            patch.object(rag_tasks, "SyncSourceService", return_value=sources),
            patch.object(
                rag_tasks.sync_log_repo,
                "get_by_id",
                new=AsyncMock(
                    return_value=MagicMock(
                        collection_name=source.collection_name,
                        organization_id=source.organization_id,
                        knowledge_base_id=KB_ID,
                        status="running",
                    )
                ),
            ),
            patch("app.services.rag_sync.RAGSyncService", return_value=sync_svc),
            # This class is about `complete_sync`/`update_after_sync`, not the
            # whole-attempt notification write the same branch also makes
            # (#1598) - covered separately in `tests/test_notifications.py`
            # and `tests/test_coverage_edges.py`. Left real, `sync_failed`
            # would resolve `_source_knowledge_base` and an audience against this
            # fixture's plain `MagicMock` database.
            patch.object(rag_tasks, "_source_knowledge_base", new=AsyncMock(return_value=None)),
            patch.object(rag_tasks, "NotificationService", return_value=AsyncMock()),
        ):
            yield sources, sync_svc

    async def test_an_unknown_connector_completes_the_passed_in_log_as_errored(self):
        log_id = str(uuid.uuid4())
        source = self._source(connector_type="not_a_real_connector")
        async with self._refusing(source=source) as (sources, sync_svc):
            answer = await rag_tasks._run_source_sync(str(uuid.uuid4()), sync_log_id=log_id)

        assert answer["status"] == "error"
        sync_svc.complete_sync.assert_awaited_once()
        assert sync_svc.complete_sync.await_args.args[0] == log_id
        assert sync_svc.complete_sync.await_args.kwargs["status"] == "error"
        sources.update_after_sync.assert_awaited_once()

    async def test_a_source_with_no_collection_completes_the_passed_in_log_as_errored(self):
        log_id = str(uuid.uuid4())
        source = self._source(collection_name=None)
        async with self._refusing(source=source) as (_sources, sync_svc):
            answer = await rag_tasks._run_source_sync(str(uuid.uuid4()), sync_log_id=log_id)

        assert answer["status"] == "error"
        sync_svc.complete_sync.assert_awaited_once()
        assert sync_svc.complete_sync.await_args.args[0] == log_id
        assert sync_svc.complete_sync.await_args.kwargs["status"] == "error"

    @pytest.mark.security
    async def test_a_source_with_no_knowledge_base_writes_nothing(self):
        """Its base was deleted, or the upgrade could not attribute it: it keeps a
        collection name, and syncing by that name would write into whichever base
        holds it, or unfiled (#2551)."""
        log_id = str(uuid.uuid4())
        source = self._source()
        with patch.object(rag_tasks, "_ingestion_service") as ingestion:
            async with self._refusing(source=source) as (sources, sync_svc):
                answer = await rag_tasks._run_source_sync(str(uuid.uuid4()), sync_log_id=log_id)

        assert answer == {
            "status": "error",
            "message": "Source has no knowledge base. Assign it to one before syncing it again.",
        }
        assert sync_svc.complete_sync.await_args.args[0] == log_id
        sources.update_after_sync.assert_awaited_once()
        ingestion.assert_not_called()

    async def test_a_scheduler_dispatch_with_no_log_yet_tries_to_complete_none(self):
        """No `sync_log_id` means no log was ever created for this attempt - the
        source's own `last_sync_status` is still set, but there is nothing to
        complete, and the call must not be made with a log id of `None`."""
        source = self._source(collection_name=None)
        async with self._refusing(source=source) as (sources, sync_svc):
            answer = await rag_tasks._run_source_sync(str(uuid.uuid4()), sync_log_id=None)

        assert answer["status"] == "error"
        sync_svc.complete_sync.assert_not_awaited()
        sources.update_after_sync.assert_awaited_once()


async def test_connected_source_passes_the_refreshable_grant_through_listing_and_download():
    from app.services.integrations import AccountToken

    connector = _connector()
    account = AccountToken(connection_id=uuid.uuid4(), provider="google", api_key="private-token")
    with patch.object(
        rag_tasks, "_refreshable_source_account", new=AsyncMock(return_value=account)
    ) as grant:
        async with _syncing(
            mode="full",
            listing=[],
            connector=connector,
            connection_id=account.connection_id,
            legacy=True,
        ):
            await rag_tasks._run_source_sync(str(uuid.uuid4()), sync_log_id=str(uuid.uuid4()))
    assert grant.await_args.kwargs["connection_id"] == account.connection_id
    assert grant.await_args.kwargs["provider"] == "google"
    assert connector.list_files.await_args.args[1] is account
    assert connector.download_file.await_args.kwargs["credential"] is account


async def test_usage_policy_refusal_stops_source_before_next_file_and_retains_partial_receipt():
    from app.agents.capabilities.budget import record_ambient_cost
    from app.core.exceptions import EmbeddingBudgetError

    connector = _connector()
    connector.list_files.return_value = RemoteListing(
        files=[
            RemoteFile(id="one", name="one.md", source_path="gdrive://one"),
            RemoteFile(id="two", name="two.md", source_path="gdrive://two"),
        ]
    )
    async with _syncing(mode="full", listing=[], connector=connector) as (ingest, documents):

        async def refuse(**_):
            record_ambient_cost("custom", None)
            raise EmbeddingBudgetError(message="usage unavailable")

        ingest.side_effect = refuse
        answer = await rag_tasks._run_source_sync(str(uuid.uuid4()), sync_log_id=str(uuid.uuid4()))
        receipt = rag_tasks._record_embedding_spend
        receipt.assert_awaited_once()
        assert receipt.call_args.args[0].has_unpriced_models
    assert answer["status"] == "error"
    ingest.assert_awaited_once()
    documents.fail_ingestion.assert_awaited_once()
    connector.download_file.assert_awaited_once()
    connector.aclose.assert_awaited_once()


async def test_an_unusable_description_model_stops_the_source_and_names_it():
    """The next file would meet the same refusal: the run ends at the first, the
    way it does when the embedding budget refuses, and the log says why."""
    refusal = "The image description model cannot be used (ModelAuthenticationError)"
    connector = _connector()
    connector.list_files.return_value = RemoteListing(
        files=[
            RemoteFile(id="one", name="one.md", source_path="gdrive://one"),
            RemoteFile(id="two", name="two.md", source_path="gdrive://two"),
        ]
    )
    refused = _result()
    refused.status = IngestionStatus.ERROR
    refused.document_id = None
    refused.refused = True
    refused.model_unusable = True
    refused.error_message = refusal
    async with _syncing(mode="full", listing=[], connector=connector) as (ingest, documents):
        ingest.return_value = refused
        with patch("app.services.rag_sync.RAGSyncService") as sync_service:
            sync_service.return_value.complete_sync = AsyncMock(return_value=MagicMock())
            answer = await rag_tasks._run_source_sync(
                str(uuid.uuid4()), sync_log_id=str(uuid.uuid4())
            )
            completed = sync_service.return_value.complete_sync.await_args.kwargs
    assert answer["status"] == "error"
    ingest.assert_awaited_once()
    connector.download_file.assert_awaited_once()
    documents.fail_ingestion.assert_awaited_once()
    assert refusal in completed["error_message"]
    assert completed["failed"] == 1


@pytest.mark.parametrize("creator", [None, uuid.uuid4()])
async def test_deleted_or_unauthorized_creator_stops_a_bound_source_before_listing(creator):
    from app.core.exceptions import AuthorizationError
    from app.services.integrations import IntegrationService

    connector = _connector()
    grant = AsyncMock(side_effect=AuthorizationError(message="not authorized"))
    with (
        patch.object(IntegrationService, "source_token", grant),
        patch.object(rag_tasks, "_notify_sync_start_failure", new=AsyncMock()) as failed,
    ):
        async with _syncing(
            mode="full",
            listing=[],
            connector=connector,
            connection_id=uuid.uuid4(),
            creator=creator,
        ):
            outcome = await rag_tasks._run_source_sync(
                str(uuid.uuid4()), sync_log_id=str(uuid.uuid4())
            )
    assert outcome["status"] == "error" and "Rebind" in outcome["message"]
    failed.assert_awaited_once()
    connector.list_files.assert_not_awaited()
    if creator is None:
        grant.assert_not_awaited()
    else:
        assert grant.await_args.kwargs["person_id"] == creator
