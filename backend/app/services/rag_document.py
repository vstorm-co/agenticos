# ruff: noqa: I001 - Imports structured for Jinja2 template conditionals
"""RAG document service."""

import asyncio
import io
import logging
import os
import shutil
import tempfile
import weakref
from dataclasses import dataclass
from collections.abc import AsyncGenerator, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Any
from uuid import UUID, uuid4

import anyio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_after_rollback
from app.core.blocking import run_blocking
from PIL import Image, UnidentifiedImageError

from app.core.config import settings
from app.core.exceptions import AlreadyExistsError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.background_job import BackgroundJob
from app.db.models.rag_document import DocumentStatus, ParseState, RAGDocument
from app.db.vector_tables import VectorWriterKind, VectorScope
from app.services.rag.config import get_supported_formats
from app.services.rag.documents import has_indexable_text
from app.services.rag.editions import older_editions
from app.services.rag.ingestion import IngestionService
from app.services.rag.image_describer import DescriptionKey
from app.services.rag.models import (
    CollectionInfo,
    DocumentChunk,
    IngestionWarnings,
    PictureRecord,
)
from app.services.rag import page_render
from app.services.rag.parsed_snapshot import stored_snapshot_chunks
from app.services.rag.vectorstore import BaseVectorStore
from app.repositories import (
    collection_teardown_repo,
    knowledge_base_repo,
    organization_repo,
    rag_document_group_repo,
    rag_document_repo,
    sync_source_repo,
    user_repo,
)
from app.repositories import rag_document_picture as document_picture_repo
from app.repositories import rag_image_description as image_description_repo
from app.repositories.rag_document import CollectionScope, IngestionCounts
from app.schemas.rag import (
    DocumentEdition,
    KBDocumentQuery,
    RAGCollectionInfo,
    RAGIngestionProgress,
    RAGIngestionStatus,
    RAGIngestResponse,
    RAGDocumentPage,
    RAGDocumentPages,
    RAGParsedContent,
    RAGParsedPage,
    RAGParsedPicture,
    RAGTrackedDocumentItem,
    RAGTrackedDocumentList,
)
from app.schemas.sync_source import blank_is_absent
from app.services.file_limits import check_knowledge_upload
from app.services.file_storage import (
    delete_files_best_effort,
    get_file_storage,
    sniff_image_header,
)
from app.services.background_jobs import enqueue
from app.services.collection_access import readable_kb
from app.services import rag_scratch
from app.services.notifications import NotificationService
from app.services.spend import assert_organization_within_budget
from app.services.ingestion_config import (
    IngestionConfig,
    IngestionConfigService,
    IngestionOverride,
)
from app.worker.jobs import (
    DISCARD_VECTOR_DOCUMENT,
    INGEST_DOCUMENT,
    PARSE_DOCUMENT,
    DiscardVectorDocument,
    IngestDocument,
    ParseDocument,
)

logger = logging.getLogger(__name__)


def _stream_size(source: IO[bytes]) -> int:
    """How many bytes `source` holds, leaving it at the start."""
    size = source.seek(0, os.SEEK_END)
    source.seek(0)
    return size


def _copy_whole(source: IO[bytes], destination: Path) -> None:
    """Copy all of `source`, wherever an earlier reader left it."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    source.seek(0)
    with destination.open("wb") as target:
        shutil.copyfileobj(source, target)


def _drawable(data: bytes) -> bool:
    """Whether an image's declared canvas is one a browser can be asked to decode.

    Read from the header alone; the pixels are never decoded here.
    """
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
    except Image.DecompressionBombError, UnidentifiedImageError, OSError:
        return False
    return 0 < width * height <= settings.CHAT_IMAGE_MAX_PIXELS


@dataclass(frozen=True, slots=True)
class AgentPicture:
    """A stored picture an agent may open: where it is and what it is, not its bytes."""

    storage_path: str
    size: int
    mime_type: str
    document: RAGDocument
    page: int


_ORIGINAL_COPIES = 4
"""Object-store originals copied to this host's temporary storage at once.

An upload is at most `MAX_UPLOAD_SIZE_MB`, so four copies bound the disk a burst
of page requests can take; a fifth waits for one to be removed.
"""
_copy_gates: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)

_PAGE_RENDERS = 2
"""Page previews this process draws at once.

A render holds up to `page_render.MAX_PIXELS` of RGB, about 36 MB, and the file
pool would otherwise run as many as it has threads; two bound what a burst of
page requests can add to an API process. A third waits for one to finish.
"""
_render_gates: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


def _loop_gate(
    gates: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore], size: int
) -> asyncio.Semaphore:
    """The running loop's own semaphore from `gates`, made at `size` on first use."""
    loop = asyncio.get_running_loop()
    gate = gates.get(loop)
    if gate is None:
        gate = gates[loop] = asyncio.Semaphore(size)
    return gate


def _ingestion_status(counts: IngestionCounts) -> RAGIngestionStatus:
    """`indexing` while any document is processing; a failed one is terminal."""
    return RAGIngestionStatus(
        indexing_status="indexing" if counts.processing else "complete",
        processing_count=counts.processing,
        parsing_count=counts.parsing,
        indexed_count=counts.indexed,
        failed_count=counts.failed,
    )


def _ingestion_progress(
    doc: RAGDocument, job_statuses: Collection[str] | None = None
) -> RAGIngestionProgress | None:
    """Progress of a processing document.

    `job_statuses` are the statuses of the `ingest-document` jobs for this
    document and dispatch attempt, when the caller looked them up.
    """
    if doc.status != DocumentStatus.PROCESSING:
        return None
    snapshot = doc.ingestion_progress
    if snapshot is None or snapshot["dispatch_attempt"] != doc.ingestion_attempt:
        # Queueing and fetching the original can stall before the parser reports.
        since = doc.updated_at or doc.created_at
        if job_statuses and "queued" in job_statuses and "running" not in job_statuses:
            # Still waiting in the queue: not stuck, and nothing to retry.
            return RAGIngestionProgress(
                stage="waiting", milestone_at=since or datetime.now(UTC), may_be_stuck=False
            )
        if since is None or datetime.now(UTC) - since < timedelta(minutes=5):
            return None
        return RAGIngestionProgress(stage="parsing", milestone_at=since, may_be_stuck=True)
    milestone_at = datetime.fromisoformat(snapshot["milestone_at"])
    return RAGIngestionProgress(
        stage=snapshot["stage"],
        completed=snapshot["completed"],
        total=snapshot["total"],
        milestone_at=milestone_at,
        may_be_stuck=datetime.now(UTC) - milestone_at >= timedelta(minutes=5),
    )


async def _ingest_job_statuses(
    db: AsyncSession, docs: Sequence[RAGDocument]
) -> dict[UUID, set[str]]:
    """Statuses of the ingest jobs of the processing documents, read in one query."""
    wanted = {
        str(doc.id): doc.ingestion_attempt
        for doc in docs
        if doc.status == DocumentStatus.PROCESSING
    }
    if not wanted:
        return {}
    result = await db.execute(
        select(
            BackgroundJob.payload["rag_document_id"].astext,
            BackgroundJob.payload["attempt"].astext,
            BackgroundJob.status,
        ).where(
            BackgroundJob.kind == "ingest-document",
            BackgroundJob.payload["rag_document_id"].astext.in_(list(wanted)),
        )
    )
    found: dict[UUID, set[str]] = {}
    for doc_id, attempt, status in result.all():
        if doc_id in wanted and attempt == str(wanted[doc_id]):
            found.setdefault(UUID(doc_id), set()).add(status)
    return found


def _tracked_item(
    doc: RAGDocument, job_statuses: Collection[str] | None = None
) -> RAGTrackedDocumentItem:
    """One tracked document, including what actually read it.

    `parser` is projected out of the stored configuration rather than kept in
    a column of its own, so the headline answer and the full record cannot drift
    apart. A document ingested before any of this was recorded has an empty
    configuration and reports `None`, which is the truth: nobody wrote it down.
    """
    return RAGTrackedDocumentItem(
        id=str(doc.id),
        collection_name=doc.collection_name,
        filename=doc.filename,
        filesize=doc.filesize,
        filetype=doc.filetype,
        status=doc.status,
        error_message=doc.error_message,
        vector_document_id=doc.vector_document_id,
        chunk_count=doc.chunk_count,
        has_file=bool(doc.storage_path),
        parse_state=doc.parse_state,
        has_parsed_content=bool(
            (doc.status == DocumentStatus.STORED and doc.parsed_content_path)
            or (doc.status == DocumentStatus.DONE and doc.vector_document_id)
        ),
        created_at=doc.created_at.isoformat() if doc.created_at else None,
        completed_at=doc.completed_at.isoformat() if doc.completed_at else None,
        parser=str(doc.ingestion_config["pdf_parser"]) if doc.ingestion_config else None,
        image_description_model=doc.image_description_model,
        embedding_model=doc.embedding_model,
        was_overridden=doc.ingestion_override is not None,
        organizational_unit=doc.organizational_unit,
        ingestion_progress=_ingestion_progress(doc, job_statuses),
        ingestion_warnings=(
            IngestionWarnings.model_validate(doc.ingestion_warnings)
            if doc.ingestion_warnings
            else None
        ),
    )


def _picture_in_scope(doc: RAGDocument, scope: VectorScope | None, organization_id: UUID) -> bool:
    """Whether a search under `scope` reads this document's chunks: the rule the vector filter applies.

    A collection with no scope is one the search resolved to no base, so it reads nothing here.
    """
    if scope is None:
        return False
    if scope.knowledge_base_id is None:
        return doc.organization_id == scope.tenant and (
            not scope.operator_unfiled_only
            or (doc.knowledge_base_id is None and doc.writer_kind == VectorWriterKind.OPERATOR)
        )
    if doc.knowledge_base_id is not None:
        return doc.knowledge_base_id in (
            scope.knowledge_base_id,
            *scope.additional_knowledge_base_ids,
        )
    return (
        scope.takes_unfiled
        and doc.organization_id == scope.tenant
        and (not scope.operator_unfiled_only or doc.writer_kind == VectorWriterKind.OPERATOR)
    )


class RAGDocumentService:
    """Service for RAG document tracking and lifecycle management."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_documents(
        self, *, scopes: list[CollectionScope], skip: int = 0, limit: int = 50
    ) -> RAGTrackedDocumentList:
        """List a page of tracked RAG documents in the given collections.

        `scopes` - the knowledge bases the caller reads, see
        `rag_document_repo.get_all` - is required and takes no default on
        purpose: the caller decides which collections it is entitled to see, and
        there is no way to ask for "all of them" by forgetting to say. An empty
        list is an empty answer.
        """
        rows, total = await rag_document_repo.get_all(
            self.db, scopes=scopes, skip=skip, limit=limit
        )
        jobs = await _ingest_job_statuses(self.db, rows)
        return RAGTrackedDocumentList(
            items=[_tracked_item(d, jobs.get(d.id)) for d in rows],
            total=total,
        )

    async def list_for_kb(self, *, kb_id: UUID, query: KBDocumentQuery) -> RAGTrackedDocumentList:
        """List documents ingested into a Knowledge Base, paginated, optionally by name."""
        replaced = (
            await self._replaced(kb_id)
            if query.versions in ("current", "older")
            else dict[str, bool]()
        )
        rows, total = await rag_document_repo.get_for_kb(
            self.db,
            kb_id,
            skip=query.skip,
            limit=query.limit,
            filename=query.filename,
            name_contains=query.name_contains,
            parser=query.parser,
            status=query.status,
            sort_by=query.sort_by,
            direction=query.direction,
            ungrouped=query.versions == "ungrouped",
            only=replaced if query.versions == "older" else None,
            without=replaced if query.versions == "current" else (),
        )
        editions = await self._editions(kb_id, rows)
        jobs = await _ingest_job_statuses(self.db, rows)
        return RAGTrackedDocumentList(
            items=[
                _tracked_item(d, jobs.get(d.id)).model_copy(update={"edition": editions.get(d.id)})
                for d in rows
            ],
            total=total,
        )

    async def _replaced(self, kb_id: UUID) -> dict[str, bool]:
        """The stored documents of this base that a normal search leaves out, and whether
        each is a duplicate."""
        kb = await knowledge_base_repo.get_by_id(self.db, kb_id)
        if kb is None:
            return {}
        files = await rag_document_group_repo.searchable_editions(
            self.db, collection_name=kb.collection_name, knowledge_base_ids=[kb_id]
        )
        return {edition.document_id: edition.is_copy for edition in older_editions(files)}

    async def _editions(
        self, kb_id: UUID, rows: Sequence[RAGDocument]
    ) -> dict[UUID, DocumentEdition]:
        """What the grouped files of one page are editions of, as a search of the base sees them."""
        grouped = {
            row.id: (row, row.document_group_id)
            for row in rows
            if row.document_group_id is not None
        }
        if not grouped:
            return {}
        if not await knowledge_base_repo.editions_enabled(self.db, kb_id):
            return {}
        names = await rag_document_group_repo.names_of(self.db, kb_id)
        places = await rag_document_group_repo.places_of(self.db, names.keys())
        left_out = await self._replaced(kb_id)
        return {
            row_id: DocumentEdition.model_validate(
                {
                    "group_id": group_id,
                    "document": names[group_id],
                    "label": row.edition_label,
                    "number": places[group_id].index(row.edition_position or 0) + 1,
                    "count": len(places[group_id]),
                    "searched": row.vector_document_id is not None
                    and row.vector_document_id not in left_out,
                    "duplicate": left_out.get(row.vector_document_id or "", False),
                    "decided_by": row.edition_decided_by,
                }
            )
            for row_id, (row, group_id) in grouped.items()
            if group_id in names
        }

    async def collection_info(
        self, info: CollectionInfo, *, kb: KnowledgeBase
    ) -> RAGCollectionInfo:
        """The vector store's statistics, with where the collection's documents stand.

        `kb` is the knowledge base the caller was authorized through, and the
        count is that base's rows (`rag_document_repo.in_collection_scope`), the
        ones the document listing shows for it. `total_vectors` is counted by the
        caller in the base's own vector scope, so a same-named base of the same
        tenant is not summed in (#2537).
        """
        counts = await rag_document_repo.ingestion_counts(self.db, scope=CollectionScope.of(kb))
        return RAGCollectionInfo(
            name=info.name,
            total_vectors=info.total_vectors,
            dim=info.dim,
            **_ingestion_status(counts).model_dump(),
        )

    async def ingestion_for_kb(self, kb_id: UUID) -> RAGIngestionStatus:
        """Where one knowledge base's documents stand - the rows `list_for_kb` lists."""
        counts = await rag_document_repo.ingestion_counts_for_kb(self.db, kb_id)
        return _ingestion_status(counts)

    async def tracked_with_jobs(self, doc: RAGDocument) -> RAGTrackedDocumentItem:
        """One document as the listings show it, with its ingest job status looked up."""
        jobs = await _ingest_job_statuses(self.db, [doc])
        return _tracked_item(doc, jobs.get(doc.id))

    def tracked(self, doc: RAGDocument) -> RAGTrackedDocumentItem:
        """One document as the listings show it, for a caller that polls a single row."""
        return _tracked_item(doc)

    async def get_document(self, doc_id: str) -> RAGDocument:
        """Get a RAG document by ID.

        Raises:
            NotFoundError: If document does not exist.
        """
        doc = await rag_document_repo.get_by_id(self.db, UUID(doc_id))
        if not doc:
            raise NotFoundError(
                message="Document not found",
                details={"doc_id": doc_id},
            )
        return doc

    async def hold_ingestion_name(self, collection_name: str) -> None:
        """Hold a CLI destination through its tracking-row insert, refusing queued drops.

        The teardown uses this lock before reserving a name and deleting its rows.
        A CLI insert therefore either precedes that delete or observes its tombstone.
        """
        if not await collection_teardown_repo.hold_unreserved(self.db, collection_name):
            raise BadRequestError(
                message="Collection is being deleted. Try again shortly.",
                details={"collection": collection_name},
            )

    async def audit_unfiled_provenance(
        self, collection_name: str
    ) -> rag_document_repo.UnfiledProvenanceCounts:
        """Read-only aggregate audit for the server operator, never an API grant."""
        return await rag_document_repo.unfiled_provenance_counts(self.db, collection_name)

    async def confirm_operator_unfiled(self, collection_name: str) -> int:
        """Apply an explicit operator assertion to this name's unknown unfiled data."""
        await self.hold_ingestion_name(collection_name)
        return await rag_document_repo.confirm_operator_unfiled(self.db, collection_name)

    async def create_document(
        self,
        *,
        collection_name: str,
        filename: str,
        filesize: int,
        filetype: str,
        storage_path: str | None = None,
        source_path: str | None = None,
        sync_source_id: UUID | None = None,
        organization_id: UUID | None = None,
        knowledge_base_id: UUID | None = None,
        ingestion_config: IngestionConfig | None = None,
        ingestion_override: IngestionOverride | None = None,
        image_description_model: str | None = None,
        embedding_model: str | None = None,
        organizational_unit: str | None = None,
        initiated_by_user_id: UUID | None = None,
        knowledge_gap_topic_id: UUID | None = None,
        writer_kind: VectorWriterKind = VectorWriterKind.DOCUMENT,
        status: DocumentStatus = DocumentStatus.PROCESSING,
    ) -> RAGDocument:
        """Create a new RAG document tracking record.

        `source_path` is how the ingest addressed the file, and it is what lets a
        later run find this row again - `discard_failed` retires a previous
        attempt at the *same file* rather than at the same basename, which two
        keys in one bucket share (#996).

        An **upload passes none**, and that is the point of the argument being
        optional. A browser upload's only name is its basename, which is not an
        address: two people can upload different `report.pdf`s and, with
        `replace=false`, mean both to exist. Retiring by that name would delete
        the first one's failed row - its diagnosis, its retry and its stored file
        - for a caller who asked for no such thing.

        `initiated_by_user_id` is who to notify about this document's outcome
        (#1598) - `dispatch_upload` passes its caller's; a sync or a CLI ingest
        passes none, and their `ingestion_completed`/`ingestion_failed` falls
        back to the organization's administrators instead.

        `organizational_unit` is which part of the organization this document
        belongs to - the FA-039 retrieval dimension. It is stored on the row so
        the worker reads what this upload decided rather than a flow parameter a
        queued run would not carry, exactly as the resolved `ingestion_config`
        is. `None` leaves the dimension absent, which is what every chunk
        carried before anything wrote it (#1777).

        `sync_source_id` is the source a connector sync ingested this for, and
        the row is opened claimed by it: that claim is what lets a later run of
        the source remove it once it is no longer listed (`unlisted_by_source`).

        `knowledge_gap_topic_id` is the knowledge gap topic a person wrote the
        document for, when they added it from the topic.
        The previous attempts retired are those in the new row's own scope - the
        base it is filed under, else the unfiled rows of `organization_id` - and
        never another tenant's or another base's at the same path (#2747).

        Raises:
            NotFoundError: If `knowledge_base_id` names no knowledge base.
        """
        if source_path:
            scope = await self._filing_scope(knowledge_base_id)
            pictures = await rag_document_repo.failed_attempt_pictures(
                self.db,
                collection_name=collection_name,
                source_path=source_path,
                organization_id=organization_id,
                scope=scope,
            )
            await rag_document_repo.discard_failed(
                self.db,
                collection_name=collection_name,
                source_path=source_path,
                organization_id=organization_id,
                scope=scope,
            )
            if pictures:
                from app.core.background import spawn_after_commit
                from app.services.file_storage import delete_files_best_effort

                spawn_after_commit(
                    self.db,
                    delete_files_best_effort(pictures),
                    name="delete-discarded-pictures",
                )
        return await rag_document_repo.create(
            self.db,
            collection_name=collection_name,
            filename=filename,
            filesize=filesize,
            filetype=filetype,
            storage_path=storage_path or "",
            source_path=source_path,
            sync_source_id=sync_source_id,
            organization_id=organization_id,
            knowledge_base_id=knowledge_base_id,
            ingestion_config=(
                None if ingestion_config is None else ingestion_config.model_dump(mode="json")
            ),
            ingestion_override=(
                None
                if ingestion_override is None or ingestion_override.is_empty
                else ingestion_override.model_dump(mode="json", exclude_unset=True)
            ),
            image_description_model=image_description_model,
            embedding_model=embedding_model,
            organizational_unit=organizational_unit,
            initiated_by_user_id=initiated_by_user_id,
            knowledge_gap_topic_id=knowledge_gap_topic_id,
            writer_kind=writer_kind,
            status=status,
        )

    async def _filing_scope(self, knowledge_base_id: UUID | None) -> CollectionScope | None:
        """The scope of the base a new row is filed under, `None` for an unfiled one."""
        if knowledge_base_id is None:
            return None
        kb = await knowledge_base_repo.get_by_id(self.db, knowledge_base_id)
        if kb is None:
            raise NotFoundError(
                message="Knowledge base not found",
                details={"knowledge_base_id": str(knowledge_base_id)},
            )
        return CollectionScope.of(kb)

    async def dispatch_upload(
        self,
        *,
        ctx: AuthContext,
        collection: KnowledgeBase,
        file_data: bytes | IO[bytes],
        filename: str,
        replace: bool,
        vector_store: Any,
        override: IngestionOverride | None = None,
        organization_id: UUID | None = None,
        knowledge_base_id: UUID | None = None,
        organizational_unit: str | None = None,
        knowledge_gap_topic_id: UUID | None = None,
        index: bool = True,
    ) -> RAGIngestResponse:
        """Validate, persist, and queue an uploaded file for ingestion.

        With `index` false the file is kept as a stored original (`STORED`) and
        nothing is queued: it is parsed for a preview (`request_parse`) and
        indexed (`retry_ingestion`) when the uploader asks.

        Takes the `knowledge_bases` row rather than a collection name, because
        the row is what says how its documents are read. The caller has already
        resolved which collection it may write to; looking the name up again
        here would find whichever row the database returned first, and two
        organizations may share a collection name.

        `file_data` may be a seekable stream, which is then copied in chunks and
        never held whole: a request passes its spooled upload, so the memory of an
        upload does not grow with the file. The caller keeps ownership of it.

        Performs:
          0. refusal if the organization's monthly budget is already spent -
             ingesting is spending, and the check belongs before the file is
             stored rather than in a worker an hour later;
          1. refusal if the collection's vectors and this deployment's embedding
             model no longer agree - nothing else is worth doing if they do not;
          2. file-extension and size validation, the former against the parser
             *this upload* resolved to rather than the deployment's;
          3. resolution of the image-description model, so a bad profile id in
             an override is refused here and not in a worker an hour later;
          4. permanent storage via `FileStorage`;
          5. a RAGDocument recording the resolved configuration, the override
             that produced it and the organizational unit this upload named;
          6. lazy creation of the target vector collection;
          7. tmp-copy under `MEDIA_DIR/_rag_tmp` (shared with worker container);
          8. dispatch of the ingestion task on the configured task backend.
        """
        if organization_id is not None:
            await assert_organization_within_budget(self.db, organization_id)

        collection_name = collection.collection_name
        ingestion = IngestionConfigService(self.db)
        ingestion.check_embedding_model(
            collection=collection_name,
            built_with=collection.embedding_model,
            provider=collection.embedding_provider,
            dim=collection.embedding_dim,
        )

        config = IngestionConfig.model_validate(collection.ingestion_config)
        if override is not None:
            config = override.applied_to(config)
        # Every upload, not only an overridden one: an override can switch a
        # collection to a connected parser, and a stored collection's connection can
        # have been paused since. Refused here rather than in a worker.
        # Checked as the collection: an app-scoped one belongs to no organization and
        # may name only deployment-wide connections, whoever uploads to it.
        await ingestion.check_parser_connection(
            None if collection.scope == KBScope.APP.value else ctx.organization_id,
            config,
            name_field=False,
        )

        allowed = get_supported_formats(config.pdf_parser.value)
        max_size = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

        ext = Path(filename).suffix.lower()
        if ext not in allowed:
            raise BadRequestError(
                message=f"File type '{ext}' not supported",
                details={"ext": ext, "allowed": sorted(allowed), "parser": config.pdf_parser.value},
            )
        source = io.BytesIO(file_data) if isinstance(file_data, bytes) else file_data
        size = await anyio.to_thread.run_sync(_stream_size, source)
        if size > max_size:
            raise BadRequestError(
                message=f"File too large. Maximum {settings.MAX_UPLOAD_SIZE_MB}MB.",
                details={"size": size, "max_mb": settings.MAX_UPLOAD_SIZE_MB},
            )

        image_model = await ingestion.resolved_image_model(ctx.organization_id, config)

        # Refuse a write to a name mid-teardown, the way `claim` refuses a create of
        # one: the durable drop frees the name only once its table is gone, and a write
        # slipped into that window would `_ensure_collection`-recreate the table the
        # drop then destroys, orphaning this row and losing its vectors. The reservation
        # is committed with the delete, so this catches every upload that arrives after
        # it. Unlocked, so it is best-effort: the teardown takes the name and then the
        # base row (`KnowledgeBaseService._tear_down`), and nothing here holds the name.
        # Fully serialising the narrow commit-to-reserve window, and the worker
        # ingestion paths, is #1382 (#1362, #1364).
        if await collection_teardown_repo.is_reserved(self.db, collection_name):
            raise AlreadyExistsError(
                message=f"A collection named '{collection_name}' is being torn down; "
                "try again shortly",
                details={"collection": collection_name},
            )

        await check_knowledge_upload(self.db, collection, size)
        storage = get_file_storage()
        storage_path = await storage.save_stream(f"rag/{collection_name}", filename, source)
        rag_doc = await self.create_document(
            collection_name=collection_name,
            filename=filename,
            filesize=size,
            filetype=ext.lstrip("."),
            storage_path=storage_path,
            organization_id=organization_id,
            knowledge_base_id=knowledge_base_id,
            ingestion_config=config,
            ingestion_override=override,
            image_description_model=image_model,
            embedding_model=collection.embedding_model,
            organizational_unit=blank_is_absent(organizational_unit),
            initiated_by_user_id=ctx.user_id,
            knowledge_gap_topic_id=knowledge_gap_topic_id,
            status=DocumentStatus.PROCESSING if index else DocumentStatus.STORED,
        )
        doc_id = rag_doc.id

        await vector_store.create_collection(collection_name)
        if not index:
            return RAGIngestResponse(
                id=str(doc_id),
                status=DocumentStatus.STORED,
                filename=filename,
                collection=collection_name,
                message="File stored. Parse it to preview, or index it.",
            )

        await self._queue_parse(
            doc_id,
            organization_id=rag_doc.organization_id,
            collection_name=collection_name,
            filename=filename,
            source=source,
            replace=replace,
            attempt=1,
        )

        return RAGIngestResponse(
            id=str(doc_id),
            status=DocumentStatus.PROCESSING,
            filename=filename,
            collection=collection_name,
            message="File accepted. Processing in background.",
        )

    async def _queue_parse(
        self,
        doc_id: UUID,
        *,
        organization_id: UUID | None,
        collection_name: str,
        filename: str,
        source: IO[bytes],
        replace: bool,
        attempt: int,
        replace_own_only: bool = False,
        retry_pictures: bool = False,
    ) -> None:
        """Put the file where the worker can read it and dispatch the parse.

        `attempt` has no default: `dispatch_upload` passes `1`, `retry_ingestion`
        its freshly bumped value, and each is a deliberate choice at the one
        place that knows which attempt is being dispatched (#1598) - carried
        through to `complete_ingestion`/`fail_ingestion` at settlement, per
        Decision 1's "threaded through the call, not read back" rule.

        Local storage uses a shared copy under `MEDIA_DIR/_rag_tmp`, one per
        dispatch, removed once no attempt remains (`app.services.rag_scratch`).
        S3 needs no shared filesystem: the worker downloads the stored object
        into a private temporary directory for each execution.

        Queued as an `ingest-document` job in this request's transaction: the job
        reads this document by id on a session of its own, and the two commit
        together, so a worker never looks for a row that is not there yet (#417)
        and an upload whose request rolled back leaves no job behind. The job runs
        in a child process of the ingest pool, so a parse that runs out of memory
        is stopped there and written down on the job, not in the API.
        """
        scratch = rag_scratch.scratch_path(doc_id, attempt=attempt, filename=filename)
        tmp_path = str(scratch)
        if settings.FILE_STORAGE_BACKEND == "local":
            await anyio.to_thread.run_sync(_copy_whole, source, scratch)
        await enqueue(
            self.db,
            INGEST_DOCUMENT,
            IngestDocument(
                rag_document_id=doc_id,
                collection_name=collection_name,
                filepath=tmp_path,
                source_path=filename,
                replace=replace,
                replace_own_only=replace_own_only,
                retry_pictures=retry_pictures,
                attempt=attempt,
            ),
            organization_id=organization_id,
        )

    async def complete_ingestion(
        self,
        doc_id: str,
        vector_document_id: str,
        *,
        chunk_count: int,
        replaced_document_id: str | None,
        warnings: IngestionWarnings | None,
        attempt: int,
        claimed_by: Collection[UUID] = (),
        discard_replaced: VectorScope | None = None,
    ) -> bool:
        """Mark a document as successfully ingested, retiring what it replaced.

        Returns whether the chunks are tracked. A delete or retry can win after
        the vector commit and before settlement. If the row does not track these
        vectors, the caller queues their removal with `discard_untracked` (#2565).

        Neither `chunk_count` nor `replaced_document_id` has a default on
        purpose. `chunk_count` had one, `0`, and all four call sites took it -
        so every document in the product reported an empty collection that
        answered searches perfectly well (#147). `replaced_document_id` is the
        same shape of trap one step on: a call site that omits it leaves a
        stale row behind and the collection over-reports by exactly the size
        of the document just replaced. `attempt` is the same shape again, one
        layer up (#1598): it is the attempt this settlement is *about*,
        carried from whichever call dispatched it (`dispatch_upload` or
        `retry_ingestion`, by way of the `ingest-document` job) rather than read
        back from `doc.ingestion_attempt` here - a slow attempt settling after
        a newer retry has already bumped that column would otherwise steal the
        newer attempt's notification dedup key. A settlement whose `attempt`
        no longer matches the row's current one belongs to a superseded retry
        and is silently ignored, matching the delivery sweep's own "who still
        holds the claim" rule one layer up (Decision 3).

        `warnings` is the same shape of trap and always written: a completion
        that left the column alone would keep the last attempt's count of
        undescribed pictures on a document whose pictures are now all described.
        `None`, or warnings that say nothing, clear it.

        `claimed_by` are other sync sources that list the document (`add_claims`).
        They claim it here rather than in a call after this one, because placing a
        file locks the audit chain, and a source's deletion locks the source and
        then that chain.

        `discard_replaced` is the scope of an ingest that left `replaced_document_id`
        in the store (`defer_replace`). Its removal is queued only when this
        attempt still owns the row, in the settling transaction, so a superseded
        attempt never takes the index a retry may still need.
        """
        doc = await rag_document_repo.get_by_id(self.db, UUID(doc_id))
        if doc is None:
            return False
        # A picture refresh writes the same vector document under the row lock it
        # already holds, and moves no edition: taking the base now would invert the
        # order. Everything else decides about editions, so the base comes first.
        indexed = doc.vector_document_id != vector_document_id
        kb_id = doc.knowledge_base_id
        if indexed and kb_id is not None:
            if doc.organization_id is not None:
                await organization_repo.hold_key_share(self.db, doc.organization_id)
            await knowledge_base_repo.hold_for_editions(self.db, kb_id)
        stored = warnings.model_dump(mode="json", exclude_none=True) if warnings else None
        updated = await rag_document_repo.update_status(
            self.db,
            doc.id,
            status=DocumentStatus.DONE,
            vector_document_id=vector_document_id,
            chunk_count=chunk_count,
            completed_at=datetime.now(UTC),
            expected_attempt=attempt,
            ingestion_warnings=stored or None,
            clear_ingestion_warnings=not stored,
        )
        if updated is None:
            # Read past the identity map: an attempt may have committed chunks
            # before a retry took over the row and prevented settlement.
            if not await rag_document_repo.tracks_vector_document(
                self.db, doc.id, vector_document_id=vector_document_id
            ):
                return False
            logger.info(
                "Ignoring a stale ingestion settlement for %s: attempt %d no longer current",
                doc_id,
                attempt,
            )
            await self.add_claims(doc_id, sync_source_ids=claimed_by)
            return True
        await self.add_claims(doc_id, sync_source_ids=claimed_by)
        renamed = False
        if replaced_document_id:
            renamed = await rag_document_group_repo.inherit_place(
                self.db, doc.id, replaced_vector_id=replaced_document_id
            )
            await self._retire_superseded(
                collection_name=doc.collection_name,
                vector_document_id=replaced_document_id,
                keep_id=doc.id,
                source_path=doc.source_path,
            )
            if discard_replaced is not None and replaced_document_id != vector_document_id:
                await self.discard_untracked(
                    doc.collection_name, replaced_document_id, scope=discard_replaced
                )
        await self._content_changed(doc)
        if indexed and kb_id is not None:
            await self._place_by_pattern(kb_id, [doc.id], renamed=renamed)
        # No notification on the way out. A document that indexed cleanly is
        # not news: the collection already shows its status, and one row per
        # file made the ordinary case - thirty files dropped in at once -
        # thirty interruptions that buried the rows worth reading.
        # `ingestion_failed` still fires, and a connector run still reports its
        # whole-attempt figure through `sync_completed`.
        return True

    async def _place_by_pattern(
        self, knowledge_base_id: UUID, document_ids: list[UUID], *, renamed: bool
    ) -> None:
        """Let the base's name pattern place files, without letting it fail what called it.

        In a savepoint: a file that cannot be placed is indexed and searched all the
        same, and waits for a person. The caller holds the base.
        """
        from app.services.document_group import DocumentGroupService

        try:
            async with self.db.begin_nested():
                await DocumentGroupService(self.db).place_new(
                    knowledge_base_id, document_ids, renamed=renamed
                )
        except Exception:
            logger.exception("Could not place files by the name pattern of %s", knowledge_base_id)

    async def cached_image_descriptions(
        self, doc_id: str, key: DescriptionKey, digests: Collection[str]
    ) -> dict[str, str]:
        """The kept descriptions of this document's pictures, by the sha256 of their bytes."""
        return await image_description_repo.get_many(
            self.db,
            rag_document_id=UUID(doc_id),
            model=key.model,
            settings_hash=key.settings_hash,
            digests=digests,
        )

    async def remember_image_descriptions(
        self,
        doc_id: str,
        key: DescriptionKey,
        found: Mapping[str, str],
        current: Collection[str],
        *,
        attempt: int | None = None,
    ) -> None:
        """Keep `found` for this document and drop what it no longer holds.

        With `attempt`, only while that attempt still owns the row: a superseded
        worker must not prune the answers a retry saved under another model or
        prompt.

        Raises:
            IntegrityError: The document was deleted while it was parsed, which
                the caller treats as a reason to stop keeping, not to fail.
        """
        if attempt is not None and not await document_picture_repo.hold_attempt(
            self.db, UUID(doc_id), attempt=attempt
        ):
            return
        await image_description_repo.put_many(
            self.db,
            rag_document_id=UUID(doc_id),
            model=key.model,
            settings_hash=key.settings_hash,
            found=found,
        )
        await image_description_repo.retain(
            self.db,
            rag_document_id=UUID(doc_id),
            model=key.model,
            settings_hash=key.settings_hash,
            digests=current,
        )

    async def keep_picture(
        self, doc_id: str, digest: str, data: bytes, *, mime_type: str, page_num: int, attempt: int
    ) -> str | None:
        """Store one described picture of a document and return the id its tag carries.

        The same digest keeps its row and path. A newly inserted row gets a fresh
        path so a pending unlink of a dropped picture cannot remove the new file.

        Kept under the type its own bytes say, and only as PNG, JPEG, GIF or
        WebP: `mime_type` is the parser's word, and a parser service can label
        anything, HTML included, which the console would then serve from its
        own origin. A picture whose canvas is past `CHAT_IMAGE_MAX_PIXELS`, which
        a few kilobytes can declare, is not kept either, since a reader's
        browser would have to decode it whole. Either returns `None`, so its tag
        carries no id.

        Raises:
            IntegrityError: The document was deleted while it was parsed.
        """
        sniffed = sniff_image_header(data)
        if sniffed is None or not _drawable(data):
            logger.info("A picture of %s declared as %s is not an image kept", doc_id, mime_type)
            return None
        document_id = UUID(doc_id)
        if not await document_picture_repo.hold_attempt(self.db, document_id, attempt=attempt):
            return None
        # The row first: a document deleted mid-parse refuses it before any file
        # is written, so no picture is left in storage with nothing pointing at it.
        new_path = f"rag/pictures/{doc_id}/{uuid4()}"
        picture_id, storage_path = await document_picture_repo.keep(
            self.db,
            rag_document_id=document_id,
            image_sha256=digest,
            mime_type=sniffed,
            page_num=page_num,
            storage_path=new_path,
        )
        await get_file_storage().save_at(storage_path, data)
        if storage_path == new_path:
            # A new row's file: if this transaction does not commit, no row points
            # at it and a retry writes another path, so remove it on rollback. A
            # path an existing row already held stays, since that row survives.
            spawn_after_rollback(
                self.db,
                delete_files_best_effort([storage_path]),
                name="remove an uncommitted document picture",
            )
        return str(picture_id)

    async def retain_pictures(
        self, doc_id: str, digests: Collection[str], *, attempt: int
    ) -> list[str]:
        """Drop the stored pictures this document no longer holds; returns the files to delete."""
        document_id = UUID(doc_id)
        if not await document_picture_repo.hold_attempt(self.db, document_id, attempt=attempt):
            return []
        return await document_picture_repo.retain(
            self.db, rag_document_id=document_id, digests=digests
        )

    async def document_picture(self, doc_id: str, picture_id: UUID) -> tuple[str, str]:
        """Where one stored picture of this document is kept, and its media type.

        The storage path rather than the bytes: a route streams it, since a
        picture can be several megabytes and nothing meters these reads.

        Raises:
            NotFoundError: The document holds no picture with this id.
        """
        picture = await document_picture_repo.get(self.db, picture_id)
        if picture is None or str(picture.rag_document_id) != doc_id:
            raise NotFoundError(
                message="Picture not found", details={"picture_id": str(picture_id)}
            )
        return picture.storage_path, picture.mime_type

    async def readable_picture(self, ctx: AuthContext, picture_id: UUID) -> tuple[bytes, str]:
        """A stored document picture this caller may read, read whole, and its media type.

        For a caller that copies it somewhere bounded; a route streams it from
        :meth:`readable_picture_file` instead.

        Raises:
            NotFoundError: No picture with this id is within the caller's reach.
        """
        storage_path, mime_type = await self.readable_picture_file(ctx, picture_id)
        return await get_file_storage().load(storage_path), mime_type

    async def readable_picture_file(self, ctx: AuthContext, picture_id: UUID) -> tuple[str, str]:
        """Where a stored document picture this caller may read is kept, and its media type.

        Found by the id its description tag names, and held to the rule the
        knowledge base's own picture route applies: the caller must be able to
        read the base the document is in. A picture out of reach is not found,
        never refused, so an id says nothing about what lies outside it.

        Raises:
            NotFoundError: No picture with this id is within the caller's reach.
        """
        picture = await document_picture_repo.get(self.db, picture_id)
        doc = (
            await rag_document_repo.get_by_id(self.db, picture.rag_document_id)
            if picture is not None
            else None
        )
        kb = (
            await knowledge_base_repo.get_by_id(self.db, doc.knowledge_base_id)
            if doc is not None and doc.knowledge_base_id is not None
            else None
        )
        if (
            picture is None
            or doc is None
            or kb is None
            or not await readable_kb(self.db, ctx, kb)
            # The rule the base's listing uses, so the two cannot disagree.
            or not await rag_document_repo.is_in_collection_scope(
                self.db, doc.id, scope=CollectionScope.of(kb)
            )
        ):
            raise NotFoundError(
                message="Picture not found", details={"picture_id": str(picture_id)}
            )
        return picture.storage_path, picture.mime_type

    async def picture_for_agent(
        self,
        picture_id: str,
        *,
        organization_id: UUID,
        collection_names: Collection[str],
        vector_scopes: Mapping[str, VectorScope],
    ) -> AgentPicture:
        """A stored picture an agent bound to these collections may open, not yet read.

        Held to the same scope as the agent's search: a document of a collection
        the agent is not bound to, of another knowledge base on the same name, or
        of another organization is not found, never refused, so an id says
        nothing about what lies outside the agent's reach. Its size comes from
        storage, so the caller can hold it against a limit before reading it.

        Returns:
            Where it is stored, its size, media type, document and page.

        Raises:
            NotFoundError: No picture with this id is in the agent's scope.
        """
        missing = NotFoundError(message="Picture not found", details={"picture_id": picture_id})
        try:
            key = UUID(picture_id)
        except ValueError:
            raise missing from None
        picture = await document_picture_repo.get(self.db, key)
        if picture is None:
            raise missing
        doc = await rag_document_repo.get_by_id(self.db, picture.rag_document_id)
        if doc is None or doc.collection_name not in collection_names:
            raise missing
        if not _picture_in_scope(doc, vector_scopes.get(doc.collection_name), organization_id):
            raise missing
        return AgentPicture(
            storage_path=picture.storage_path,
            size=await get_file_storage().size(picture.storage_path),
            mime_type=picture.mime_type,
            document=doc,
            page=picture.page_num,
        )

    async def discard_untracked(
        self, collection_name: str, vector_document_id: str, *, scope: VectorScope
    ) -> None:
        """Queue the removal of chunks an ingestion could not attach to its tracking row.

        For a `complete_ingestion` that returned `False`, in the same transaction:
        the job is the only record of the chunks, and a removal
        that only logged its failure left them searchable for good (#2565). `scope`
        is the one the chunks were stamped with - the ingester's.
        """
        await enqueue(
            self.db,
            DISCARD_VECTOR_DOCUMENT,
            DiscardVectorDocument(
                collection=collection_name,
                vector_document_id=vector_document_id,
                tenant=scope.tenant,
                knowledge_base_id=scope.knowledge_base_id,
            ),
            organization_id=scope.tenant,
        )

    async def _content_changed(self, doc: RAGDocument) -> None:
        """Queue the eval suites of the agents that search this document's knowledge base.

        What a collection holds is what its agents answer from, and it changes
        with no publish - so the suites watching for that change are what notice.
        """
        if doc.organization_id is None or doc.knowledge_base_id is None:
            return
        from app.services.eval_suite import EvalSuiteService

        await EvalSuiteService(self.db).dependency_changed(
            organization_id=doc.organization_id,
            kind="knowledge_base",
            resource_id=doc.knowledge_base_id,
        )

    async def _retire_superseded(
        self,
        *,
        collection_name: str,
        vector_document_id: str,
        keep_id: UUID,
        source_path: str | None,
    ) -> None:
        """Drop the tracking rows for a vector document a replacement deleted.

        Every ingest path creates a fresh `rag_documents` row, including the
        replacing one - the upload, the CLI and the sync all do - while the
        vector store keeps one document. So the old row outlives the vectors it
        describes: `counts_by_scope` sums its `chunk_count` into the
        collection's total, its "view parsed content" reads a document that is
        gone, and a directory synced nightly accumulates one dead row per file
        per run.

        The stored files are unlinked by a cleanup job queued in this transaction
        (`queue_external_state_cleanup`), so a rollback leaves them beside the rows
        it restores rather than gone (#1293), and a worker restart mid-drain no
        longer orphans the ones still queued - the job is retried (#1349). An unlink
        before the commit would strand a restored row on a missing file.

        The sync sources claiming a superseded row at the replacement's own
        address claim the replacement instead: a second source re-ingesting a
        page the first also lists must not leave the first with no claim on it,
        or the second dropping the page later would remove it from under the
        first (#1879). A row at another address - one the store matched by name
        or by content - keeps its claims to itself, and they go with it.
        """
        superseded = await rag_document_repo.get_superseded(
            self.db,
            collection_name=collection_name,
            vector_document_id=vector_document_id,
            keep_id=keep_id,
        )
        if source_path is not None:
            await rag_document_repo.transfer_claims(
                self.db,
                from_ids=[stale.id for stale in superseded if stale.source_path == source_path],
                to_id=keep_id,
            )
        storage_paths = [
            path
            for stale in superseded
            for path in (stale.storage_path, stale.parsed_content_path)
            if path
        ]
        storage_paths += await document_picture_repo.storage_paths(
            self.db, [stale.id for stale in superseded]
        )
        for stale in superseded:
            await rag_document_repo.delete(self.db, stale.id)
        if storage_paths:
            from app.worker.tasks.teardown_tasks import queue_external_state_cleanup

            await queue_external_state_cleanup(self.db, storage_paths, [])

    async def record_parser_task(
        self, doc_id: str, parser_task: dict[str, object] | None, *, attempt: int
    ) -> bool:
        """Keep, or with `None` clear, the remote parse this attempt is waiting on.

        Returns False when the row is gone or a later retry superseded `attempt`;
        the parse carries on, and its settlement is fenced by the same attempt.
        """
        return await rag_document_repo.set_parser_task(
            self.db, UUID(doc_id), parser_task=parser_task, expected_attempt=attempt
        )

    async def fail_ingestion(self, doc_id: str, error_message: str, *, attempt: int) -> None:
        """Mark a document ingestion as failed.

        `attempt` carries the same "no default, threaded from dispatch, never
        read back" rule `complete_ingestion` documents (#1598): a stale
        settlement - from an attempt a later retry already superseded - is
        ignored rather than overwriting a newer attempt's own outcome.

        The document's organization and its uploader are taken `FOR KEY SHARE`
        before the status write - what the failure notification's insert takes
        anyway, only earlier. Taken after it, an account deletion holding them
        could wait for this document's row (deleting it, or clearing its
        uploader) while the notification waited for the deletion (#2682).
        """
        doc = await self.get_document(doc_id)
        if doc.status == DocumentStatus.DONE:
            return
        if (
            doc.status == DocumentStatus.PROCESSING
            and doc.vector_document_id
            and doc.ingestion_warnings
        ):
            # Even a terminal worker failure leaves the old index addressable.
            # Only a picture refresh keeps its warning when claiming the row.
            await rag_document_repo.update_status(
                self.db,
                doc.id,
                status=DocumentStatus.DONE,
                error_message=error_message,
                expected_attempt=attempt,
                only_processing=True,
            )
            return
        if doc.organization_id is not None:
            await organization_repo.hold_key_share(self.db, doc.organization_id)
        if doc.initiated_by_user_id is not None:
            await user_repo.hold_key_share(self.db, [doc.initiated_by_user_id])
        updated = await rag_document_repo.update_status(
            self.db,
            doc.id,
            status=DocumentStatus.ERROR,
            error_message=error_message,
            completed_at=datetime.now(UTC),
            expected_attempt=attempt,
        )
        if updated is None:
            logger.info(
                "Ignoring a stale ingestion settlement for %s: attempt %d no longer current",
                doc_id,
                attempt,
            )
            return
        try:
            await NotificationService(self.db).ingestion_failed(
                doc, attempt=attempt, error_message=error_message
            )
        except Exception:
            # The same best-effort boundary `complete_ingestion` draws, and
            # for a sharper reason: a worker caller runs this inside
            # `get_worker_db_context`, so an exception escaping here rolls
            # back the `ERROR` transition just recorded, and `_fail_document`
            # swallows it - leaving a failed document in `PROCESSING` for
            # ever because its failure notification could not be addressed.
            logger.exception("Failed to notify about a failed ingestion for %s", doc_id)

    async def retry_ingestion(
        self, doc_id: str, *, override: IngestionOverride | None = None, pictures_only: bool = False
    ) -> RAGDocument:
        """Index a stored original, retry failed or stalled ingestion, or fill gaps in its pictures.

        A picture retry keeps the original parser and model configuration and
        the warning until a better index is available. Outstanding warnings on
        a processing row with a vector id identify this refresh on failure.

        It reads the stored copy rather than asking for the file again: the
        upload kept one for exactly this, and a retry that needed the original
        would be an upload. `replace=True` because the previous attempt may have
        indexed some of it before failing, and a retry must not leave a document
        represented twice in a collection.

        Dispatching is the whole of the operation. Until #441 this method moved
        the row to `processing`, cleared the error message and dispatched
        nothing - so a retry replaced the diagnosis with a document that would
        stay `processing` for ever, which is worse than the failure it was
        asked to fix.

        It parses with the collection's settings as they are *now*, with an
        override on top. Given, `override` replaces the one the file was uploaded
        with - the console always sends the departures pending for the next
        uploads, since re-reading a failed file is adding it again, and an empty
        one means the collection's settings alone. `None` (an API call with no
        body) keeps the file's own. So a document that failed because OCR was off
        is retried after turning OCR on, without uploading it again. The new settings are checked the way an upload checks them (the
        parser still reads this format, its Docling connection is usable, its
        image model resolves) and written to the row in the same transaction as
        the attempt bump, so a refused retry changes nothing. A document whose
        base is gone keeps the settings it was last read with, with a given
        override on top. A Docling task kept from a deadline is still collected
        when the settings are unchanged; a change submits a new conversion
        (`app.services.rag.docling`).

        Bumps `ingestion_attempt` before dispatching (#1598): this is a
        resubmission of the same document id, not a new document, so without
        a counter a second failure would carry the same notification dedup
        key as the first and the unique constraint would silently drop it -
        exactly when a person most wants to hear that the retry failed too.

        Raises:
            NotFoundError: If document does not exist.
            BadRequestError: If the document is ineligible for retry, was ingested
                before uploads kept their file and so has nothing to re-read, or
                is an organization's filed under no knowledge base - its chunks
                would be indexed deployment-wide, where the base listing it does
                not read (#2568).
        """
        doc = await self.get_document(doc_id)
        retrying_stalled = doc.status == DocumentStatus.PROCESSING
        stalled_progress = None
        if pictures_only:
            warning = IngestionWarnings.model_validate(
                doc.ingestion_warnings or {}
            ).image_description
            if (
                doc.status != DocumentStatus.DONE
                or not doc.vector_document_id
                or warning is None
                or not 0 < warning.failed <= warning.total
                or override is not None
            ):
                raise BadRequestError(
                    message="Only indexed documents with missing picture descriptions can be retried"
                )
        elif doc.status not in (DocumentStatus.ERROR, DocumentStatus.STORED):
            jobs = await _ingest_job_statuses(self.db, [doc])
            progress = _ingestion_progress(doc, jobs.get(doc.id))
            if progress is None or not progress.may_be_stuck:
                raise BadRequestError(
                    message="Only failed, stored or stalled documents can be indexed",
                    details={"doc_id": doc_id, "status": doc.status},
                )
            stalled_progress = doc.ingestion_progress
        if not doc.storage_path:
            raise BadRequestError(
                message="This document has no stored file to re-read; upload it again",
                details={"doc_id": doc_id, "filename": doc.filename},
            )
        if doc.knowledge_base_id is None and doc.organization_id is not None:
            # Listed by its organization's bases, but its chunks are written and
            # deleted as deployment-wide (`vector_scope`), where those bases do not
            # read. One with no organization is an app-scoped base's, which does.
            raise BadRequestError(
                message="This document is filed under no knowledge base; upload it again",
                details={"doc_id": doc_id, "filename": doc.filename},
            )
        if doc.parse_state == ParseState.PARSING:
            raise BadRequestError(
                message="This document is still being parsed; index it once the parse ends",
                details={"doc_id": doc_id},
            )
        if doc.status == DocumentStatus.STORED:
            if doc.filesize > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
                raise BadRequestError(
                    message="This original exceeds the deployment's ingestion size limit"
                )
            if doc.knowledge_base_id is None:
                raise BadRequestError(
                    message="Choose a knowledge base before indexing this original"
                )
            if await knowledge_base_repo.get_by_id(self.db, doc.knowledge_base_id) is None:
                raise NotFoundError(message="Knowledge base not found")
        if not pictures_only:
            await self._take_current_settings(doc, override=override)
        file_data = await get_file_storage().load(doc.storage_path)
        new_attempt = doc.ingestion_attempt + 1
        updated = await rag_document_repo.update_status(
            self.db,
            doc.id,
            status=DocumentStatus.PROCESSING,
            error_message="",
            completed_at=None,
            clear_ingestion_warnings=not pictures_only,
            ingestion_attempt=new_attempt,
            # Conditioned on the attempt this read still saw, not an
            # unconditional write - two concurrent retries reading the same
            # `doc.ingestion_attempt` must not both compute and dispatch the
            # same `new_attempt`, which is exactly the collision
            # `expected_attempt` closes for `complete_ingestion`/
            # `fail_ingestion` one layer up.
            expected_attempt=doc.ingestion_attempt,
            ingestion_config=doc.ingestion_config,
            # The check above read the row before the awaits since; a preview
            # admitted meanwhile is refused here, in the same statement.
            unless_parsing=True,
            retrying_stalled=retrying_stalled,
            stalled_progress=stalled_progress,
        )
        if updated is None:
            if await rag_document_repo.is_parsing(self.db, doc.id):
                raise BadRequestError(
                    message="This document is still being parsed; index it once the parse ends",
                    details={"doc_id": doc_id},
                )
            if retrying_stalled:
                raise BadRequestError(
                    message="The document is no longer stalled",
                    details={"doc_id": doc_id},
                )
            raise NotFoundError(message="Document not found", details={"doc_id": doc_id})
        await self._queue_parse(
            updated.id,
            organization_id=updated.organization_id,
            collection_name=updated.collection_name,
            filename=updated.filename,
            source=io.BytesIO(file_data),
            replace=True,
            attempt=new_attempt,
            # What the failed attempt itself may have left, not another upload of
            # the same file: that one is a row somebody can see, and a retry must
            # not delete it behind their back.
            replace_own_only=True,
            retry_pictures=pictures_only,
        )
        return updated

    async def request_parse(
        self, doc_id: str, *, override: IngestionOverride | None
    ) -> RAGDocument:
        """Parse a stored original for a preview, without indexing it.

        Reads it with its base's current settings and `override` as an index
        would (`_take_current_settings`), and queues a `parse-document` job that
        writes the parsed-text snapshot the document's Parsed view reads. The
        previous snapshot's file is removed once this commits.

        Raises:
            BadRequestError: If the document is not a stored original with its
                file, is filed under no knowledge base, or is already parsing.
        """
        doc = await self.get_document(doc_id)
        storage_path = doc.storage_path
        if doc.status != DocumentStatus.STORED or not storage_path:
            raise BadRequestError(
                message="Only a stored original can be parsed before it is indexed",
                details={"doc_id": doc_id, "status": doc.status},
            )
        if doc.knowledge_base_id is None:
            raise BadRequestError(message="Choose a knowledge base before parsing this original")
        if doc.parse_state == ParseState.PARSING:
            raise BadRequestError(
                message="This document is already being parsed", details={"doc_id": doc_id}
            )
        if doc.organization_id is not None:
            await assert_organization_within_budget(self.db, doc.organization_id)
        await self._take_current_settings(doc, override=override)
        previous = doc.parsed_content_path
        dispatch = uuid4()
        started = await rag_document_repo.start_parse(self.db, doc.id, dispatch=dispatch)
        if started is None:
            raise BadRequestError(
                message="This document is already being parsed", details={"doc_id": doc_id}
            )
        if previous:
            from app.core.background import spawn_after_commit
            from app.services.file_storage import delete_files_best_effort

            spawn_after_commit(
                self.db, delete_files_best_effort([previous]), name="delete-parsed-snapshot"
            )
        scratch = rag_scratch.preview_scratch_path(started.id, filename=started.filename)
        if settings.FILE_STORAGE_BACKEND == "local":
            file_data = await get_file_storage().load(storage_path)
            scratch.parent.mkdir(parents=True, exist_ok=True)
            async with await anyio.open_file(scratch, "wb") as file:
                await file.write(file_data)
        await enqueue(
            self.db,
            PARSE_DOCUMENT,
            ParseDocument(
                rag_document_id=started.id,
                dispatch=dispatch,
                collection_name=started.collection_name,
                filepath=str(scratch),
                source_path=started.filename,
            ),
            organization_id=started.organization_id,
        )
        return started

    async def complete_parse(
        self,
        doc_id: str,
        *,
        dispatch: UUID,
        parsed_content_path: str,
        pictures: list[PictureRecord],
    ) -> bool:
        """Record a preview's snapshot and pictures; False when the row stopped waiting for it."""
        return await rag_document_repo.settle_parse(
            self.db,
            UUID(doc_id),
            dispatch=dispatch,
            state=ParseState.PARSED,
            parsed_content_path=parsed_content_path,
            pictures=[picture.model_dump(mode="json") for picture in pictures],
        )

    async def fail_parse(self, doc_id: str, *, dispatch: UUID, error_message: str) -> bool:
        """Put a preview's failure on the row; False when the row stopped waiting for it."""
        return await rag_document_repo.settle_parse(
            self.db,
            UUID(doc_id),
            dispatch=dispatch,
            state=ParseState.FAILED,
            error_message=error_message,
        )

    async def vector_scope(self, doc: RAGDocument) -> VectorScope:
        """The scope this document's chunks are stamped and read under (#1684, #2537).

        Off the knowledge base the document is tracked under, not `organization_id`
        on the row: an app-scoped base's documents carry the uploader's
        organization for billing, but their vectors are deployment-wide and carry
        no tenant, so scoping a read or a delete by the row's organization would
        miss them. A document with no base, or whose base is gone, is
        deployment-wide: no tenant and no base.
        """
        if doc.knowledge_base_id is None:
            return VectorScope(tenant=None)
        kb = await knowledge_base_repo.get_by_id(self.db, doc.knowledge_base_id)
        return kb.vector_scope if kb is not None else VectorScope(tenant=None)

    async def _take_current_settings(
        self, doc: RAGDocument, *, override: IngestionOverride | None
    ) -> None:
        """Point a failed document at its base's current settings, checked as an upload is.

        Raises:
            BadRequestError: If the base's parser no longer reads this format, or
                its Docling connection or image model is not usable.
        """
        kb = (
            None
            if doc.knowledge_base_id is None
            else await knowledge_base_repo.get_by_id(self.db, doc.knowledge_base_id)
        )
        if kb is None and override is None:
            return
        # A base that is gone has no current settings; an override then lands on
        # the ones the document was last read with.
        config = IngestionConfig.model_validate(
            doc.ingestion_config if kb is None else kb.ingestion_config
        )
        if override is not None:
            config = override.applied_to(config)
        elif doc.ingestion_override:
            config = IngestionOverride.model_validate(doc.ingestion_override).applied_to(config)
        ingestion = IngestionConfigService(self.db)
        await ingestion.check_parser_connection(
            None if kb is not None and kb.scope == KBScope.APP.value else doc.organization_id,
            config,
            name_field=False,
        )
        ext = f".{doc.filetype}".lower()
        if ext not in get_supported_formats(config.pdf_parser.value):
            raise BadRequestError(
                message=(
                    f"This collection's parser no longer reads '{ext}' files; "
                    "change its parser or upload the file to another collection"
                ),
                details={"doc_id": doc.id, "ext": ext, "parser": config.pdf_parser.value},
            )
        doc.ingestion_config = config.model_dump(mode="json")
        if override is not None:
            doc.ingestion_override = (
                None if override.is_empty else override.model_dump(mode="json", exclude_unset=True)
            )
        doc.image_description_model = (
            None
            if doc.organization_id is None
            else await ingestion.resolved_image_model(doc.organization_id, config)
        )
        await self.db.flush()

    async def delete_document(
        self,
        doc_id: str,
        ingestion_service: IngestionService,
    ) -> None:
        """Delete a document's row, then its vectors and its file after the commit.

        The row goes in the request's transaction; the vector-store entry and the
        stored file are removed only once it commits (`spawn_after_commit`). Doing
        either before the commit strands a rolled-back delete on state already gone -
        a restored row pointing at vectors, or a file, the failed request deleted
        anyway (#1293, #1347). Both are best-effort in the background: `remove_document`
        catches its own store failures, and an escaped one is logged by the background
        runner rather than raised. The store rides the process's vector engine, not
        this request's session, so the deferred coroutine may hold it safely.

        A settled document's cleanup stays in-process, where the bulk teardown paths
        (`_retire_superseded`, `KnowledgeBaseService.delete` and
        `delete_for_rag_collection`) queue theirs as a durable job (#1349): the leak
        a lost single-document task would strand is one file and one document's
        vectors, and a durable job per document delete is disproportionate to that.
        A vector id discovered only by the delete belongs to an ingest that settled
        concurrently; queue that removal durably, like the row-gone settlement path.

        **`ingestion_service` has no default, and that is the whole of it.** It
        was `Any = None`, and the vector cleanup ran only when a caller happened
        to pass one - so `DELETE /kb/{kb_id}/documents/{doc_id}`, which did not,
        removed the row and left the content searchable. A collection then held a
        document nobody could see, delete or re-ingest, because the next
        `new_only` sync matched its unchanged hash and skipped it (#992). That is
        the same trap `complete_ingestion` describes one method down: an argument
        the caller may omit is an argument some caller will.
        """
        doc = await self.get_document(doc_id)
        collection_name = doc.collection_name
        # The scope the chunks were stamped with at ingest - the knowledge base's
        # own - so the vector delete is confined to them and cannot reach another
        # org's or base's document in a collection whose name they share (#1684,
        # #2537). Read now, before the row is deleted.
        scope = await self.vector_scope(doc)
        loaded_vector_id = doc.vector_document_id
        # The vector id comes from the delete, not `doc`: the caller may have loaded
        # the row before an ingest settled it, and a delete that waited on that
        # settlement deletes the settled row. A row still without one belongs to an
        # ingest whose settlement removes its own chunks (#2565).
        deleted = await rag_document_repo.delete_with_vectors(self.db, doc.id)
        await self._content_changed(doc)

        from app.core.background import spawn_after_commit

        for vector_document_id in deleted.vector_document_ids:
            if vector_document_id != loaded_vector_id:
                await self.discard_untracked(collection_name, vector_document_id, scope=scope)
                continue
            spawn_after_commit(
                self.db,
                ingestion_service.remove_document(collection_name, vector_document_id, scope=scope),
                name="delete-document-vectors",
            )
        if deleted.storage_paths:
            from app.services.file_storage import delete_files_best_effort

            spawn_after_commit(
                self.db,
                delete_files_best_effort(deleted.storage_paths),
                name="delete-document-file",
            )
        # The parse scratch copies too (#2681), for a document still processing - and
        # one a deployment from before #2681 never removed. A job still parsing one
        # finds its row gone and ends as a refusal; the hourly sweep is the backstop
        # for a copy this best-effort task loses.
        spawn_after_commit(
            self.db,
            rag_scratch.discard_document(
                doc.id,
                filename=doc.filename,
                attempts=doc.ingestion_attempt,
            ),
            name="delete-document-scratch",
        )

    async def unlisted_by_source(
        self, *, sync_source_id: UUID, scope: CollectionScope, listed: set[str]
    ) -> list[RAGDocument]:
        """The documents a source claims that its latest listing no longer names.

        `listed` is every `source_path` the listing answered, whether or not this
        run ingested it: a file skipped as unchanged, or one that failed to
        download, is still there.
        """
        rows = await rag_document_repo.get_settled_for_sync_source(
            self.db, sync_source_id=sync_source_id, scope=scope
        )
        return [row for row in rows if row.source_path not in listed]

    async def release_claim(self, doc_id: str, *, sync_source_id: UUID) -> RAGDocument | None:
        """Withdraw this source's claim, or answer the document for it to remove.

        The document is locked first, until this session's transaction ends
        (`lock_for_removal`). When another source feeding the collection still
        claims it, this source's claim is dropped and the answer is `None`, as
        it is for a row already gone. Otherwise this source is the last to list
        it: its claim stays, and the locked row is answered for the caller to
        remove whole in the same transaction - vectors first, then
        `forget_document` - so a vector delete that fails leaves it claimed and
        the next run of this source tries again (#1879).
        """
        row_id = UUID(doc_id)
        doc = await rag_document_repo.lock_for_removal(self.db, row_id)
        if doc is None:
            return None
        if not await rag_document_repo.is_claimed_by_another_source(
            self.db, row_id, sync_source_id=sync_source_id
        ):
            return doc
        await rag_document_repo.delete_claim(self.db, row_id, sync_source_id=sync_source_id)
        return None

    async def claim_listed(
        self, *, sync_source_id: UUID, scope: CollectionScope, documents: set[tuple[str, str]]
    ) -> None:
        """Claim the stored documents at addresses a sync listed (`claim_listed`).

        `documents` are `(source_path, vector_document_id)` pairs, each the
        stored document the run found at a listed file's address.
        """
        await rag_document_repo.claim_listed(
            self.db,
            sync_source_id=sync_source_id,
            scope=scope,
            documents=documents,
        )

    async def refresh_names(
        self, *, sync_source_id: UUID, scope: CollectionScope, names: dict[str, str]
    ) -> None:
        """Show the names a sync's source reports for the documents it skipped (`refresh_names`).

        A file the base's name pattern had placed is placed again under its new name,
        or let go when it no longer fits. One a person decided about stays.
        """
        if names:
            # Before the rows, the order everything that moves an edition takes.
            if scope.tenant is not None:
                await organization_repo.hold_key_share(self.db, scope.tenant)
            await knowledge_base_repo.hold_for_editions(self.db, scope.knowledge_base_id)
        renamed = await rag_document_repo.refresh_names(
            self.db, sync_source_id=sync_source_id, scope=scope, names=names
        )
        if renamed:
            await self._place_by_pattern(scope.knowledge_base_id, renamed, renamed=True)

    async def add_claims(self, doc_id: str, *, sync_source_ids: Collection[UUID]) -> None:
        """Claim a settled document for other sources that list its address (`add_claims`).

        A source deleted meanwhile lists nothing any more and is passed over.
        """
        if not sync_source_ids:
            return
        held = await sync_source_repo.hold_key_share(self.db, sync_source_ids)
        await rag_document_repo.add_claims(self.db, UUID(doc_id), sync_source_ids=held)

    async def claimants(self, doc_ids: list[str]) -> set[UUID]:
        """Every source claiming any of these documents."""
        return await rag_document_repo.get_claimants(self.db, [UUID(doc_id) for doc_id in doc_ids])

    async def stale_for_source(
        self, *, sync_source_id: UUID, scope: CollectionScope
    ) -> list[RAGDocument]:
        """The rows a dead run of this source left `PROCESSING` (`get_stale_for_sync_source`)."""
        return await rag_document_repo.get_stale_for_sync_source(
            self.db, sync_source_id=sync_source_id, scope=scope
        )

    async def settled_at(
        self, *, sync_source_id: UUID, scope: CollectionScope, source_path: str
    ) -> list[RAGDocument]:
        """The settled rows this source claims at one address."""
        rows = await rag_document_repo.get_settled_for_sync_source(
            self.db, sync_source_id=sync_source_id, scope=scope
        )
        return [row for row in rows if row.source_path == source_path]

    async def tracked_vector_ids(
        self, *, scope: CollectionScope, vector_document_ids: set[str]
    ) -> set[str]:
        """Which of these stored documents some row of the collection tracks."""
        return await rag_document_repo.get_tracked_vector_ids(
            self.db, scope=scope, vector_document_ids=vector_document_ids
        )

    async def forget_document(self, doc_id: str) -> None:
        """Delete a document's row alone, once its vectors are already gone.

        The worker's half of `delete_document`: a sync removing what its source
        no longer lists holds the ingester for the collection, removes the
        vectors through it first and calls this only when that succeeded - so a
        failed vector delete leaves the row for the next run to try again,
        rather than vectors nothing tracks. A synced document stores no
        original, only the pictures its description tags name.
        """
        doc = await rag_document_repo.get_by_id(self.db, UUID(doc_id))
        if doc is None:
            return
        pictures = await document_picture_repo.storage_paths(self.db, [doc.id])
        await rag_document_repo.delete(self.db, doc.id)
        await self._content_changed(doc)
        if pictures:
            from app.core.background import spawn_after_commit
            from app.services.file_storage import delete_files_best_effort

            spawn_after_commit(
                self.db, delete_files_best_effort(pictures), name="delete-document-pictures"
            )

    async def get_parsed_content(
        self, doc_id: str, vector_store: BaseVectorStore
    ) -> RAGParsedContent:
        """How a document parsed: its stored chunks, grouped back into pages.

        Stored imports read their parsed-text snapshot; completed ingestions
        read the indexed chunks. Both reconstruct the recorded content rather
        than re-running a parse that may involve OCR or a paid API.

        `has_text` uses `has_indexable_text`, not `.strip()`: markdown
        reconstruction wraps an unreadable scan in an empty fenced block, which
        is not whitespace and would otherwise pass for content.

        Raises:
            NotFoundError: If the document has neither an available imported
                parsed snapshot nor completed indexed content.
        """
        doc = await self.get_document(doc_id)
        chunks: list[DocumentChunk]
        if doc.status == DocumentStatus.STORED and doc.parsed_content_path:
            chunks = [
                DocumentChunk.model_validate(chunk.model_dump())
                async for chunk in stored_snapshot_chunks(
                    get_file_storage(), doc.parsed_content_path
                )
            ]
            chunks.sort(key=lambda chunk: (chunk.page_num, chunk.chunk_num))
        elif doc.status != DocumentStatus.DONE or not doc.vector_document_id:
            raise NotFoundError(
                message="No parsed content for this document",
                details={"doc_id": doc_id, "status": doc.status},
            )

        else:
            chunks = await vector_store.get_document_chunks(
                doc.collection_name, doc.vector_document_id, await self.vector_scope(doc)
            )

        pages: list[RAGParsedPage] = []
        for chunk in chunks:
            if not pages or pages[-1].page_num != chunk.page_num:
                pages.append(RAGParsedPage(page_num=chunk.page_num, chunks=[], has_text=False))
            pages[-1].chunks.append(chunk.content)
            if has_indexable_text(chunk.content):
                pages[-1].has_text = True

        return RAGParsedContent(
            id=str(doc.id),
            filename=doc.filename,
            parser=str(doc.ingestion_config["pdf_parser"]) if doc.ingestion_config else None,
            chunk_count=len(chunks),
            has_text=any(page.has_text for page in pages),
            pages=pages,
            describes_pictures=doc.ingestion_config.get("describe_images") is True,
            image_model=doc.image_description_model,
            pictures=[
                RAGParsedPicture.model_validate(picture) for picture in doc.parse_pictures or []
            ]
            if doc.status == DocumentStatus.STORED
            else [],
        )

    async def original_pages(self, doc_id: str) -> RAGDocumentPages:
        """The pages of a document's PDF original; none for any other file."""
        async with self._pdf_original(doc_id) as source:
            if source is None:
                return RAGDocumentPages(pages=[])
            sizes = await run_blocking(page_render.page_sizes, source)
        return RAGDocumentPages(
            pages=[
                RAGDocumentPage(page_num=number, width=width, height=height)
                for number, (width, height) in enumerate(sizes, start=1)
            ]
        )

    async def render_original_page(self, doc_id: str, page_num: int, width: int) -> bytes:
        """One page of a document's PDF original, as a JPEG.

        Raises:
            NotFoundError: If the original is not a stored PDF, or has no such page.
        """
        async with self._pdf_original(doc_id) as source:
            if source is None:
                image = None
            else:
                async with _loop_gate(_render_gates, _PAGE_RENDERS):
                    image = await run_blocking(page_render.render_page, source, page_num, width)
        if image is None:
            raise NotFoundError(
                message="No such page in this document's original",
                details={"doc_id": doc_id, "page_num": page_num},
            )
        return image

    @asynccontextmanager
    async def _pdf_original(self, doc_id: str) -> AsyncGenerator[Path | None]:
        """The stored PDF original as a file on this host; None for any other file.

        An object store's original is streamed to a temporary file and removed
        once the caller is done, rather than read whole: a page request holding
        an upload of up to the size limit in memory, while its render waits on
        the shared pool, adds up across concurrent requests. At most
        `_ORIGINAL_COPIES` such files exist at once, so a burst cannot fill the
        host's temporary storage either.
        """
        doc = await self.get_document(doc_id)
        storage = get_file_storage()
        if (
            doc.filetype != "pdf"
            or not doc.storage_path
            or not await storage.exists(doc.storage_path)
        ):
            yield None
            return
        local = storage.get_full_path(doc.storage_path)
        if local is not None:
            yield local
            return
        async with _loop_gate(_copy_gates, _ORIGINAL_COPIES):
            handle, name = tempfile.mkstemp(prefix="agenticos-original-", suffix=".pdf")
            os.close(handle)
            copy = anyio.Path(name)
            try:
                async with await anyio.open_file(name, "wb") as out:
                    async for chunk in await storage.open_stream(doc.storage_path):
                        await out.write(chunk)
                yield Path(name)
            finally:
                with anyio.CancelScope(shield=True):
                    await copy.unlink(missing_ok=True)

    async def get_download_info(self, doc_id: str) -> tuple[str, str, str]:
        """Get file download information for a document.

        Returns:
            Tuple of (storage_path, filename, mime_type). The storage path the
            backend wrote, not a path on this host: an object store has no
            second kind, and the route hands this to the one place that knows how
            to turn either into a response (#1423).

        Raises:
            NotFoundError: If document or its file does not exist.
        """
        doc = await self.get_document(doc_id)
        if not doc.storage_path:
            raise NotFoundError(message="No file stored for this document")

        if not await get_file_storage().exists(doc.storage_path):
            raise NotFoundError(message="File not found on disk")

        mime_map = {
            "pdf": "application/pdf",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "txt": "text/plain",
            "md": "text/markdown",
        }
        mime_type = mime_map.get(doc.filetype, "application/octet-stream")
        return doc.storage_path, doc.filename, mime_type
