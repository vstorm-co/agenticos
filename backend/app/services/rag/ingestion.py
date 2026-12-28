import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from app.core.exceptions import AppException, EmbeddingBudgetError
from app.core.ingestion_progress import IngestionProgressReporter, IngestionProgressStage
from app.db.vector_tables import VectorScope, VectorWriterKind
from app.services.rag.documents import DocumentProcessor
from app.services.rag.failures import IngestionStage, failure_summary
from app.services.rag.image_describer import ImageModelUnusable
from app.services.rag.models import (
    Document,
    DocumentInfo,
    IngestionResult,
    IngestionStatus,
    PictureFailures,
)
from app.services.rag.parser_errors import ParserRefused
from app.services.rag.vectorstore import BaseVectorStore, KnowledgeBaseRemovedError

logger = logging.getLogger(__name__)


_HEARTBEAT_SECONDS = 60.0


class _RememberingProgress:
    """Forwards progress reports and remembers the last one, so a heartbeat can repeat it."""

    def __init__(self, inner: IngestionProgressReporter) -> None:
        self._inner = inner
        self.stage: IngestionProgressStage | None = None
        self.completed: int | None = None
        self.total: int | None = None

    async def __call__(
        self,
        stage: IngestionProgressStage,
        /,
        completed: int | None = None,
        total: int | None = None,
    ) -> None:
        self.stage, self.completed, self.total = stage, completed, total
        await self._inner(stage, completed, total)

    async def beat(self) -> None:
        if self.stage is not None:
            await self._inner(self.stage, self.completed, self.total)


async def _with_heartbeat[T](progress: _RememberingProgress | None, work: Awaitable[T]) -> T:
    """Await `work`, refreshing the last milestone while it runs.

    Embedding a document and waiting on an external parser can take longer than
    the stuck threshold without reporting, so the milestone is refreshed while
    the step is still alive.
    """
    if progress is None:
        return await work

    async def beat() -> None:
        while True:
            await asyncio.sleep(_HEARTBEAT_SECONDS)
            try:
                await progress.beat()
            except Exception:
                # A failed refresh (for example a refused connection while
                # Postgres restarts) must not fail a document whose work is done.
                logger.warning("Could not refresh the indexing milestone", exc_info=True)

    task = asyncio.create_task(beat())
    try:
        return await work
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


class _CollectionRemoved(AppException):
    """The collection was deleted while a file was being ingested into it.

    Carried into `_failed` so the failure names a cause. The document row is
    usually gone by then (#1275), but a default base cleared with a sync running
    keeps its row (#1382), so the message is one of ours and may be stored."""

    message = "The collection was removed while this file was parsed"


@dataclass(frozen=True)
class PictureRetry:
    """The published index and counts a picture retry must improve on."""

    vector_id: str
    attempt: int
    previous: PictureFailures

    def prepare_replacement(self, document: Document) -> None:
        """Keep the original vector id, and refuse a replacement with no gain."""
        outcome = document.picture_outcome
        if (
            outcome is None
            or outcome.total != self.previous.total
            or outcome.failed >= self.previous.failed
        ):
            raise ParserRefused(
                message="No additional pictures were described. The previous index was kept."
            )
        document.id = self.vector_id
        for chunk in document.chunked_pages or []:
            chunk.parent_doc_id = document.id


@dataclass(frozen=True)
class StoredDocument:
    """What a collection already holds for the file being ingested.

    Both fields or neither: they are facts about one document, and returning
    them together is what stops a caller pairing one document's id with
    another's hash (#548). Absent means no match, not an empty document - a
    stored hash of `""` is reported as `None` for the same reason every caller
    gates on truthiness.
    """

    document_id: str | None = None
    content_hash: str | None = None
    source_revision: str | None = None
    filename: str | None = None


def _stored(doc: DocumentInfo) -> StoredDocument:
    meta = doc.additional_info or {}
    return StoredDocument(
        document_id=doc.document_id,
        content_hash=meta.get("content_hash") or None,
        source_revision=meta.get("source_revision") or None,
        filename=doc.filename or None,
    )


class IngestionService:
    """File → Parse/Chunk → Deduplicate → Embed/Store → Query-Ready."""

    def __init__(
        self,
        processor: DocumentProcessor,
        vector_store: BaseVectorStore,
        on_event: Callable[..., Awaitable[None]] | None = None,
        scope: VectorScope | None = None,
        writer_kind: VectorWriterKind = VectorWriterKind.DOCUMENT,
    ):
        self._writer_kind = writer_kind
        self.processor = processor
        self.store = vector_store
        self._on_event = on_event
        # The knowledge base this ingester's collection belongs to, resolved once by
        # whoever built this service (the uploading document's base, the sync
        # source's, the flow's) rather than passed per file: its tenant and the
        # base itself. It stamps every chunk written and scopes the
        # existing-document lookup and the replace-delete, so one organization
        # cannot find, overwrite or delete another's document in a collection
        # whose name they share (#1684), nor one base another's of the same tenant
        # (#2537). Omitted, it is the deployment-wide tenant with no base - the
        # CLI, a collection no base claims. Bound rather than per-call because
        # `ingest_file` has many callers and an argument each may omit is one some
        # caller will (the trap #992 was).
        self._scope = scope if scope is not None else VectorScope(tenant=None)

    @property
    def scope(self) -> VectorScope:
        """The knowledge base this ingester writes for, as the store scopes it."""
        return self._scope

    async def _emit(self, event: str, data: dict[str, object]) -> None:
        if self._on_event:
            try:
                await self._on_event(event, data)
            except Exception as e:
                logger.warning("Webhook event dispatch failed: %s", e)

    async def existing_document(
        self, collection_name: str, source_path: str, *, content_hash: str = ""
    ) -> StoredDocument:
        """The stored document this file refers to, id and hash together.

        The precedence and the single-document invariant belong to the store's
        `find_existing_document`: a `source_path` match beats a `filename` one
        beats a `content_hash` one (#548, #990), and the id and hash it returns
        are one document's because they come from one. `PgVectorStore` answers
        it with an indexed lookup per key rather than a full-collection read
        (#1102).

        A store that refuses the lookup answers "no match": a listing this cannot
        read is not evidence the document is absent, but treating it as a match
        would delete a document on the strength of a failed query.
        """
        try:
            doc = await self.store.find_existing_document(
                collection_name,
                source_path=source_path,
                content_hash=content_hash,
                scope=self._scope,
            )
        except Exception as exc:
            logger.warning("Could not check for existing document: %s", exc, exc_info=True)
            return StoredDocument()
        return _stored(doc) if doc is not None else StoredDocument()

    async def record_source_revision(
        self, collection_name: str, document_id: str, revision: str
    ) -> None:
        """Remember the source's revision of a document whose bytes were found unchanged.

        Written after a hash skip, so the next run can skip the download too. A
        document ingested before revisions existed adopts one this way.
        """
        await self.store.set_source_revision(
            collection_name, document_id=document_id, revision=revision, scope=self._scope
        )

    async def record_filenames(self, collection_name: str, names: Mapping[str, str]) -> None:
        """Show documents' chunks under the names their source reports now.

        `names` maps a stored document id to its current name. For files skipped as
        unchanged whose name moved: the stored name is part of what search shows and
        what a document is listed as, and nothing else rewrites it without a re-ingest.
        """
        await self.store.set_filenames(collection_name, names=names, scope=self._scope)

    async def document_ids_at(self, collection_name: str, source_path: str) -> list[str]:
        """Every stored document at exactly this address, in the ingester's scope.

        Unlike `existing_document`, a store that refuses the lookup raises: this
        answers what may be deleted, and "none" on the strength of a failed query
        would delete a row whose vectors are still searchable.
        """
        return await self.store.document_ids_at(
            collection_name, source_path=source_path, scope=self._scope
        )

    def replaces_only_its_own(
        self, collection_name: str, source_path: str, known: str | None
    ) -> Callable[[str], Awaitable[bool]]:
        """A `may_replace` for a file at `source_path`: its own document and no other.

        `ingest_file`'s lookup falls back to a content-hash match when nothing is
        stored at the file's own path, and another file with the same bytes is not
        this one's earlier copy: replacing it deleted that file's vectors and its row.
        Allowed are `known`, the document the caller found for this file before
        ingesting (a path match, or a legacy unaddressed one by name), and any
        document at the path now, which another writer may have put there since.
        """

        async def allowed(found: str) -> bool:
            return found == known or found in await self.document_ids_at(
                collection_name, source_path
            )

        return allowed

    async def ingest_file(
        self,
        filepath: Path,
        collection_name: str,
        replace: bool = True,
        source_path: str = "",
        *,
        still_wanted: Callable[[], Awaitable[bool]] | None = None,
        may_replace: Callable[[str], Awaitable[bool]] | None = None,
        picture_retry: PictureRetry | None = None,
        progress: IngestionProgressReporter | None = None,
        defer_replace: bool = False,
        rag_document_id: UUID | None = None,
        ingestion_attempt: int | None = None,
        source: str | None = None,
        organizational_unit: str | None = None,
        doc_date: str | None = None,
        source_revision: str = "",
        display_name: str | None = None,
    ) -> IngestionResult:
        """`source_path` accepts URI schemes like gdrive://id or s3://bucket/key.

        `display_name` is the name the document is shown under, when the address is
        not one a person reads: `dropbox://id:...` ends in the file's id, and the
        last segment of the address is what the chunks would otherwise carry. The
        address still decides which stored document this is; the name decides only
        what it is called.

        Parsing and indexing are caught separately so that the failure this
        returns can say which of the two gave up. It is the one thing the
        caller cannot work out afterwards, and the difference between a file
        this collection's parser does not read and an embedding credential the
        provider refused.

        `rag_document_id` is the trusted tracking-row id supplied by a worker.
        The vector store holds it through the chunk commit, refusing a write
        whose document was cleared after the earlier gate.

        `still_wanted` is checked after the parse and before the write: parsing a
        large file is slow, and if the collection is dropped while it runs, the
        insert's `CREATE TABLE IF NOT EXISTS` would resurrect the dropped table
        and leave an untracked one behind (#1275). A caller that can tell whether
        the collection still exists passes it so the write is skipped instead.

        The **security-bearing** tenant and base stamped on every chunk (the
        conjunct retrieval ANDs into every query) are `self._scope` - resolved
        once from the collection's knowledge base by whoever built this service,
        never a per-call argument. It used to also ride `document.metadata.organization_id`,
        set here from a caller-supplied `organization_id` naming whichever
        organization was *paying* for the embeddings; those agree for an org base,
        but not for an app-scoped one, where the scope's tenant is `None` even though a
        real organization uploaded and paid. Trusting the caller's value left an
        app-scoped base's chunks stamped with whichever organization uploaded
        first - unreachable by both the `IS NULL` scope meant to match them and
        every organization's own equality scope (#1684, FA-039). `document.metadata.organization_id`
        is now mirrored from the scope's tenant alone, so it can only ever agree with
        the value `_build_chunk_metadata` stamps. `source`, `organizational_unit`
        and `doc_date` are the FA-039 business metadata; `document_type` is derived
        here from the parsed filetype (P1). All ride `document.metadata`, so
        `_build_chunk_metadata` writes them per chunk with no change to the write
        path.
        """
        remembered = _RememberingProgress(progress) if progress is not None else None
        try:
            if remembered is not None:
                await remembered("parsing")
                document = await _with_heartbeat(
                    remembered, self.processor.process_file(filepath, progress=remembered)
                )
            else:
                document = await self.processor.process_file(filepath)
            document.metadata.rag_document_id = rag_document_id
            document.metadata.ingestion_attempt = ingestion_attempt
            if picture_retry is not None:
                picture_retry.prepare_replacement(document)
        except ParserRefused as exc:
            # The server's own refusal: retrying the same file against the same
            # server says the same thing, so the worker ends the document instead.
            logger.warning("The document parser refused %s", filepath.name)
            return self._failed(
                exc, stage=IngestionStage.PARSE, filename=filepath.name, refused=True
            )
        except ImageModelUnusable as exc:
            # The description model cannot be used (key, model, quota): another
            # attempt says the same, and indexing without the pictures would hide it.
            logger.warning("The image description model cannot be used for %s", filepath.name)
            return self._failed(
                exc,
                stage=IngestionStage.PARSE,
                filename=filepath.name,
                refused=True,
                model_unusable=True,
            )
        except Exception as exc:
            logger.exception("Parsing failed for %s", filepath.name)
            return self._failed(exc, stage=IngestionStage.PARSE, filename=filepath.name)

        try:
            if source_path:
                document.metadata.source_path = source_path
                document.metadata.filename = display_name or Path(source_path).name

            # Trusted, security-bearing tenant plus the business dimensions. Set
            # before insert_document so _build_chunk_metadata carries them. Mirrors
            # the scope's tenant - never a caller-supplied organization_id, which is
            # the paying organization and can disagree with it for an app-scoped base.
            tenant = self._scope.tenant
            document.metadata.organization_id = str(tenant) if tenant is not None else None
            document.metadata.source = source
            document.metadata.organizational_unit = organizational_unit
            document.metadata.doc_date = doc_date
            document.metadata.source_revision = source_revision
            # document_type is the stored filetype/extension, a pure derivation
            # (FA-039 P1). A richer semantic document_category is deferred pending
            # issue-owner confirmation - do not overload document_type with it.
            # Lower-cased so it matches the closed vocabulary (built from the
            # lower-case parser format lists) and the routing that already lowers
            # `suffix.lower()`: `filetype` keeps the original case for display, but
            # a `REPORT.PDF` must be filterable as `pdf`, the only casing a caller
            # can submit past `RetrievalFilters` validation (FA-039 P1).
            filetype = document.metadata.filetype
            document.metadata.document_type = filetype.lower() if filetype else None

            existing_id = None
            if replace and picture_retry is None:
                existing_id = (
                    await self.existing_document(
                        collection_name,
                        document.metadata.source_path or "",
                        content_hash=document.metadata.content_hash or "",
                    )
                ).document_id
                # A retry replaces what its own failed attempt left, never a copy
                # another row tracks - that is a document somebody uploaded.
                if existing_id and may_replace is not None and not await may_replace(existing_id):
                    existing_id = None

            # Inserted before the old one is removed, not after. `insert_document`
            # is where the embeddings are computed, so a provider that refuses
            # between the two statements used to leave the collection with
            # *neither* document - permanently, since the failure is returned
            # rather than raised and nothing retries it. This order fails the
            # other way: a delete that does not happen leaves both, which is
            # visible, searchable and fixable, where neither was none of those
            # (#990).
            if still_wanted is not None and not await still_wanted():
                # The collection was torn down while this file parsed. Its
                # document row went with it, so there is nothing to complete -
                # and writing now would have `_ensure_collection` recreate the
                # dropped table and leave an untracked one holding these vectors
                # (#1275). Abort before the write rather than resurrect it.
                logger.info(
                    "Skipping index for %s: collection %s is gone", filepath.name, collection_name
                )
                return self._failed(
                    _CollectionRemoved(details={"collection": collection_name}),
                    stage=IngestionStage.INDEX,
                    filename=filepath.name,
                    refused=True,
                )

            try:
                if remembered is not None:
                    await remembered("indexing")
                document.metadata.writer_kind = self._writer_kind
                if picture_retry is not None:
                    await _with_heartbeat(
                        remembered,
                        self.store.insert_document(
                            collection_name=collection_name,
                            document=document,
                            scope=self._scope,
                            refresh_attempt=picture_retry.attempt,
                        ),
                    )
                else:
                    await _with_heartbeat(
                        remembered,
                        self.store.insert_document(
                            collection_name=collection_name,
                            document=document,
                            scope=self._scope,
                        ),
                    )
            except KnowledgeBaseRemovedError as exc:
                # Lost the race with a delete (#2561, #2747): expected, no traceback.
                logger.info(
                    "Skipping index for %s: its base, document or table is going", filepath.name
                )
                return self._failed(
                    exc, stage=IngestionStage.INDEX, filename=filepath.name, refused=True
                )

            if existing_id and defer_replace:
                # The caller retires the replaced document when it settles, in the
                # transaction that checks its attempt still owns the row. Deleted
                # here, a retry that took over after the write above would find the
                # old index gone and this one discarded as untracked.
                logger.info("Stored %s; %s is retired when it settles", filepath.name, existing_id)
            elif existing_id:
                try:
                    await self.store.delete_document(collection_name, existing_id, self._scope)
                except Exception:
                    # The ingest *succeeded*: the document asked for is stored.
                    # Failing here used to be reported as a failed ingest, which
                    # made the tracking row say `error` with no vector id while
                    # the vectors existed - and the next attempt at the file then
                    # retired that row as a failure and orphaned them (#996).
                    # What is wrong is that an old document lingers, which is a
                    # duplicate somebody can see and delete.
                    logger.exception(
                        "Stored %s but could not remove the document it replaces (%s)",
                        filepath.name,
                        existing_id,
                    )
                    existing_id = None
                else:
                    logger.info(
                        "Replaced existing document %s for '%s'", existing_id, filepath.name
                    )

            action = "replaced" if existing_id else "ingested"
            chunk_count = len(document.chunked_pages or [])

            await self._emit(
                "rag.document.ingested",
                {
                    "document_id": document.id,
                    "filename": filepath.name,
                    "collection": collection_name,
                    "action": action,
                    "chunks": chunk_count,
                    "source_path": document.metadata.source_path,
                },
            )

            return IngestionResult(
                status=IngestionStatus.DONE,
                document_id=document.id,
                message=f"Successfully {action} '{filepath.name}'",
                chunk_count=chunk_count,
                replaced_document_id=existing_id,
                warnings=document.ingestion_warnings(),
            )

        except EmbeddingBudgetError:
            raise
        except Exception as exc:
            logger.exception("Indexing failed for %s", filepath.name)
            return self._failed(exc, stage=IngestionStage.INDEX, filename=filepath.name)

    @staticmethod
    def _failed(
        exc: Exception,
        *,
        stage: IngestionStage,
        filename: str,
        refused: bool = False,
        model_unusable: bool = False,
    ) -> IngestionResult:
        """The failure a caller may store, for an exception it may not.

        `error_message` reaches `rag_documents` and the documents page, so it
        carries the stage and the exception's type rather than its text - see
        `app.services.rag.failures` for why (#423). The text itself is in the
        `logger.exception` above each call, which also replaced a
        `logger.error(..., e)` that dropped the traceback: that traceback is now
        the only full copy of what the upstream said.
        """
        return IngestionResult(
            status=IngestionStatus.ERROR,
            error_message=failure_summary(exc, stage=stage),
            message=f"Failed to process {filename}",
            refused=refused,
            model_unusable=model_unusable,
        )

    async def remove_document(
        self, collection_name: str, document_id: str, scope: VectorScope | None = None
    ) -> bool:
        """Wipes all traces of a document from the vector store.

        `scope` confines the delete to one knowledge base's rows on the shared
        runtime table (#1684, #2537). A caller that holds the document's own row -
        the tracking service, the retention sweep - passes the scope of the base
        it is filed under, exactly the tags the chunks were stamped with at
        ingest. Omitted, the ingester's own bound scope stands in.
        """
        scoped = self._scope if scope is None else scope
        try:
            await self.store.delete_document(
                collection_name=collection_name,
                document_id=document_id,
                scope=scoped,
            )
            await self._emit(
                "rag.document.deleted",
                {
                    "document_id": document_id,
                    "collection": collection_name,
                },
            )
            return True
        except Exception as e:
            logger.error("Failed to delete document %s: %s", document_id, e)
            return False
