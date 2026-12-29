"""RAG document repository (PostgreSQL async).

Contains database operations for RAGDocument entities.
"""

import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Self, cast
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    String,
    all_,
    and_,
    any_,
    case,
    column,
    exists,
    func,
    literal,
    or_,
    select,
    table,
    text,
    tuple_,
    union_all,
    values,
)
from sqlalchemy import delete as sql_delete
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError
from app.core.ingestion_progress import IngestionProgressSnapshot
from app.db.base import Base
from app.db.models.knowledge_base import KBScope, KnowledgeBase
from app.db.models.rag_document import DocumentStatus, ParseState, RAGDocument
from app.db.models.rag_document_claim import RAGDocumentClaim
from app.db.models.sync_source import SyncSource
from app.db.vector_tables import VECTOR_TABLE_PREFIX, VectorWriterKind, validate_collection_name
from app.repositories import rag_document_picture as document_picture_repo

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CollectionCounts:
    """What one collection holds, as the listing reports it.

    `documents` counts every tracked row; `indexed` counts only those that
    finished. They differ while something is parsing and stay different when
    something failed, which is exactly the state a listing should be able to
    show - "12 documents" on a collection where four died reads as working.
    """

    documents: int
    chunks: int
    indexed: int
    file_types: tuple[str, ...] = ()
    failed: int = 0


@dataclass(frozen=True)
class IngestionCounts:
    """Where a collection's, or a knowledge base's, documents are in their ingestion.

    `processing` is every row the pipeline has not settled - a queued upload is
    already `processing`, there is no separate pending state in the column.
    """

    processing: int
    indexed: int
    failed: int
    parsing: int = 0


@dataclass(frozen=True)
class CollectionScope:
    """One knowledge base's share of its collection: the rows it holds.

    Keyed on the base rather than on the collection's name and organization,
    because neither says whose a row is. The name is not unique, and an
    app-scoped base and a personal base outside any organization both have no
    organization: on (name, organization) alone, the app base - readable by
    every member of every organization - held the person's documents (#2486).
    """

    knowledge_base_id: UUID
    collection_name: str
    # The base's vector tenant: its organization, `None` for an app-scoped base
    # or a personal one outside any organization.
    tenant: UUID | None
    # Whether rows filed under no base are this base's - see `in_collection_scope`.
    takes_unfiled: bool
    operator_unfiled_only: bool = False

    @classmethod
    def of(cls, kb: KnowledgeBase) -> Self:
        """The scope of this knowledge base."""
        vectors = kb.vector_scope
        return cls(
            knowledge_base_id=kb.id,
            collection_name=kb.collection_name,
            tenant=vectors.tenant,
            takes_unfiled=vectors.takes_unfiled,
            operator_unfiled_only=vectors.operator_unfiled_only,
        )


def in_collection_scope(scope: CollectionScope) -> ColumnElement[bool]:
    """The documents a knowledge base holds, as a `WHERE` clause.

    A row filed under the base (`knowledge_base_id`) is the base's, whichever
    organization uploaded it - an app-scoped base takes uploads from members of
    every organization. A row filed under any other base is never this one's,
    even by the same name. A row filed under none - a deployment-wide sync, an
    upload from before documents recorded their base, a base since deleted - is
    attributed by the tag its vectors carry: an app-scoped base takes those with
    no organization and explicit operator origin, an organization's or personal base in an organization those
    with its organization. A personal base outside any organization takes none:
    its own rows are always filed under it, and the unfiled rows with no
    organization require explicit operator provenance for an app-scoped base.

    The one definition the listing, the ingestion counts and the per-document
    checks share, so a document cannot be counted in one base and opened
    through another (#2486).
    """
    owned: ColumnElement[bool] = RAGDocument.knowledge_base_id == scope.knowledge_base_id
    if scope.takes_unfiled:
        owned = or_(owned, _taken_unfiled(scope))
    return and_(RAGDocument.collection_name == scope.collection_name, owned)


def _taken_unfiled(scope: CollectionScope) -> ColumnElement[bool]:
    unfiled = _unfiled_of(scope.tenant)
    if scope.operator_unfiled_only:
        unfiled = and_(unfiled, RAGDocument.writer_kind == VectorWriterKind.OPERATOR)
    return unfiled


def _unfiled_of(tenant: UUID | None) -> ColumnElement[bool]:
    """The rows filed under no base whose tag is `tenant`'s."""
    tag = (
        RAGDocument.organization_id.is_(None)
        if tenant is None
        else RAGDocument.organization_id == tenant
    )
    return and_(RAGDocument.knowledge_base_id.is_(None), tag)


async def uploaded_bytes(db: AsyncSession, scope: CollectionScope) -> int:
    """Serialize uploads before measuring original files in this base's scope."""
    await db.execute(
        select(KnowledgeBase.id)
        .where(KnowledgeBase.id == scope.knowledge_base_id)
        .with_for_update(key_share=True)
    )
    total = await db.scalar(
        select(func.sum(RAGDocument.filesize)).where(in_collection_scope(scope))
    )
    return total or 0


async def get_by_id(db: AsyncSession, doc_id: UUID) -> RAGDocument | None:
    """Get a RAG document by ID."""
    return await db.get(RAGDocument, doc_id)


async def is_in_collection_scope(db: AsyncSession, doc_id: UUID, *, scope: CollectionScope) -> bool:
    """Whether this document is one the scope holds, by :func:`in_collection_scope`."""
    result = await db.execute(
        select(exists().where(RAGDocument.id == doc_id, in_collection_scope(scope)))
    )
    return bool(result.scalar())


async def get_all(
    db: AsyncSession,
    *,
    scopes: list[CollectionScope],
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[RAGDocument], int]:
    """A page of documents tracked in the given collections, newest first.

    Returns `(rows, total)`, the same shape as `get_for_kb`: without a bound this
    selected and serialized every row across the caller's collections, which grows
    without limit with tenant data (#27).

    Each scope is a knowledge base that authorized the listing, because a
    collection's name is not unique: which rows it holds is
    :func:`in_collection_scope`.
    """
    if not scopes:
        return [], 0
    base = select(RAGDocument).where(or_(*(in_collection_scope(scope) for scope in scopes)))
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        (
            await db.execute(
                # `id` breaks ties: a bulk import lands many rows in one
                # microsecond, and without a unique secondary key their
                # `created_at DESC` order is not stable across the pages the
                # caller reads them in (#1103).
                base.order_by(RAGDocument.created_at.desc(), RAGDocument.id.desc())
                .offset(skip)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return list(rows), int(total)


def _ids(vector_ids: Collection[str]) -> ColumnElement[Sequence[str]]:
    """One array parameter, because a base can have more of them than a statement takes."""
    return literal(list(vector_ids), ARRAY(String))


async def get_for_kb(
    db: AsyncSession,
    kb_id: UUID,
    *,
    skip: int = 0,
    limit: int = 50,
    filename: str | None = None,
    name_contains: str | None = None,
    parser: str | None = None,
    status: str | None = None,
    sort_by: Literal["filename", "parser", "status"] | None = None,
    direction: Literal["asc", "desc"] = "asc",
    ungrouped: bool = False,
    only: Collection[str] | None = None,
    without: Collection[str] = (),
) -> tuple[list[RAGDocument], int]:
    """Page through documents linked to a Knowledge Base. Returns (rows, total).

    `filename` narrows to documents with exactly that name - how a citation,
    which names a file and not a row, finds the document it came from.
    """
    base = select(RAGDocument).where(RAGDocument.knowledge_base_id == kb_id)
    if filename is not None:
        base = base.where(RAGDocument.filename == filename)
    if ungrouped:
        base = base.where(RAGDocument.document_group_id.is_(None))
    if only is not None:
        base = base.where(RAGDocument.vector_document_id == any_(_ids(only)))
    if without:
        base = base.where(
            or_(
                RAGDocument.vector_document_id.is_(None),
                RAGDocument.vector_document_id != all_(_ids(without)),
            )
        )
    if name_contains:
        base = base.where(RAGDocument.filename.icontains(name_contains, autoescape=True))
    parsed_with = RAGDocument.ingestion_config["pdf_parser"].as_string()
    if parser:
        base = base.where(
            parsed_with.is_(None) if parser == "unrecorded" else parsed_with == parser
        )
    shown_status = case((RAGDocument.parse_state == "parsing", "parsing"), else_=RAGDocument.status)
    if status == "missing_pictures":
        base = base.where(
            shown_status == DocumentStatus.DONE,
            RAGDocument.ingestion_warnings["image_description"]["failed"].as_integer() > 0,
        )
    elif status:
        base = base.where(shown_status == status)
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    if sort_by:
        key = {
            "filename": func.lower(RAGDocument.filename),
            "parser": parsed_with,
            "status": shown_status,
        }[sort_by]
        base = base.order_by((key.desc() if direction == "desc" else key.asc()).nulls_last())
    rows = (
        (
            await db.execute(
                # `id` breaks ties so a page boundary through rows sharing a
                # `created_at` neither repeats nor skips one (#1103).
                base.order_by(RAGDocument.created_at.desc(), RAGDocument.id.desc())
                .offset(skip)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return list(rows), int(total)


async def indexed_in(
    db: AsyncSession, knowledge_base_ids: Sequence[UUID], *, organization_id: UUID, limit: int
) -> list[RAGDocument]:
    """The finished documents of these collections, oldest first, at most `limit`.

    The tenant is checked on the collection, which is what an agent binds.
    """
    if not knowledge_base_ids:
        return []
    result = await db.execute(
        select(RAGDocument)
        .join(KnowledgeBase, KnowledgeBase.id == RAGDocument.knowledge_base_id)
        .where(
            RAGDocument.knowledge_base_id.in_(knowledge_base_ids),
            RAGDocument.status == DocumentStatus.DONE.value,
            KnowledgeBase.organization_id == organization_id,
        )
        .order_by(RAGDocument.created_at, RAGDocument.id)
        .limit(limit)
    )
    return list(result.scalars().all())


async def create(
    db: AsyncSession,
    *,
    collection_name: str,
    filename: str,
    filesize: int,
    filetype: str,
    storage_path: str,
    parsed_content_path: str | None = None,
    source_path: str | None = None,
    sync_source_id: UUID | None = None,
    status: DocumentStatus = DocumentStatus.PROCESSING,
    organization_id: UUID | None = None,
    knowledge_base_id: UUID | None = None,
    ingestion_config: dict[str, object] | None = None,
    ingestion_override: dict[str, object] | None = None,
    image_description_model: str | None = None,
    embedding_model: str | None = None,
    organizational_unit: str | None = None,
    initiated_by_user_id: UUID | None = None,
    knowledge_gap_topic_id: UUID | None = None,
    writer_kind: VectorWriterKind = VectorWriterKind.DOCUMENT,
) -> RAGDocument:
    """Create a new RAG document record, claimed by `sync_source_id` when a sync opens it."""
    doc = RAGDocument(
        collection_name=collection_name,
        filename=filename,
        filesize=filesize,
        filetype=filetype,
        storage_path=storage_path,
        parsed_content_path=parsed_content_path,
        source_path=source_path,
        status=status,
        organization_id=organization_id,
        knowledge_base_id=knowledge_base_id,
        ingestion_config=ingestion_config or {},
        ingestion_override=ingestion_override,
        image_description_model=image_description_model,
        embedding_model=embedding_model,
        organizational_unit=organizational_unit,
        initiated_by_user_id=initiated_by_user_id,
        knowledge_gap_topic_id=knowledge_gap_topic_id,
        writer_kind=writer_kind,
    )
    db.add(doc)
    await db.flush()
    if sync_source_id is not None:
        db.add(RAGDocumentClaim(rag_document_id=doc.id, sync_source_id=sync_source_id))
        await db.flush()
    return doc


async def start_parse(db: AsyncSession, doc_id: UUID, *, dispatch: UUID) -> RAGDocument | None:
    """Mark a stored original as parsing by `dispatch`, unless it is not stored or already parsing.

    Conditional in the statement, so two clicks cannot both queue a parse. The
    previous snapshot is unlinked from the row here; the caller removes its file.
    """
    result = await db.execute(
        sql_update(RAGDocument)
        .where(
            RAGDocument.id == doc_id,
            RAGDocument.status == DocumentStatus.STORED,
            or_(
                RAGDocument.parse_state.is_(None),
                RAGDocument.parse_state != ParseState.PARSING,
            ),
        )
        .values(
            parse_state=ParseState.PARSING,
            parse_dispatch=dispatch,
            error_message=None,
            parsed_content_path=None,
            parse_pictures=None,
        )
        .returning(RAGDocument)
        .execution_options(synchronize_session="fetch")
    )
    return result.scalar_one_or_none()


async def settle_parse(
    db: AsyncSession,
    doc_id: UUID,
    *,
    dispatch: UUID,
    state: ParseState,
    parsed_content_path: str | None = None,
    pictures: list[dict[str, object]] | None = None,
    error_message: str | None = None,
) -> bool:
    """End a preview parse, if the row is still a stored original waiting on this one.

    False when it is not - deleted, indexed, or parsed again by another job
    meanwhile - and the caller then owns the snapshot it wrote.
    """
    result = await db.execute(
        sql_update(RAGDocument)
        .where(
            RAGDocument.id == doc_id,
            RAGDocument.status == DocumentStatus.STORED,
            RAGDocument.parse_state == ParseState.PARSING,
            RAGDocument.parse_dispatch == dispatch,
        )
        .values(
            parse_state=state,
            parsed_content_path=parsed_content_path,
            parse_pictures=pictures,
            error_message=error_message,
        )
        .returning(RAGDocument.id)
        .execution_options(synchronize_session="fetch")
    )
    return result.scalar_one_or_none() is not None


async def update_status(
    db: AsyncSession,
    doc_id: UUID,
    *,
    status: DocumentStatus,
    error_message: str | None = None,
    vector_document_id: str | None = None,
    chunk_count: int | None = None,
    completed_at: Any = None,
    ingestion_attempt: int | None = None,
    expected_attempt: int | None = None,
    ingestion_config: dict[str, object] | None = None,
    ingestion_warnings: dict[str, object] | None = None,
    clear_ingestion_warnings: bool = False,
    unless_parsing: bool = False,
    only_processing: bool = False,
    retrying_stalled: bool = False,
    stalled_progress: IngestionProgressSnapshot | None = None,
) -> RAGDocument | None:
    """Update the processing status of a RAG document.

    `ingestion_attempt` is bumped only by `retry_ingestion` (#1598), at
    dispatch time - the value it writes is what `complete_ingestion`/
    `fail_ingestion` later compare their own passed `attempt` against, to
    reject a settlement that belongs to an attempt a newer retry has already
    superseded.

    `expected_attempt`, given by those two callers, folds that comparison
    into the same statement as the write instead of a separate read
    beforehand: a read-then-write leaves a window for a concurrent retry's
    bump to land in between them, where a stale settlement that read the old
    attempt just before the bump would still win an unconditional write. A
    conditional `UPDATE ... WHERE ingestion_attempt = ...` re-evaluates the
    predicate against whatever is actually committed at write time instead -
    the same "still holds the claim" guarantee `notification_repo
    .settle_delivery` gives the delivery sweep. Returns `None`, the same as
    a document that no longer exists, when the row has already moved past
    `expected_attempt`.

    `unless_parsing`, with `expected_attempt`, also refuses a row a preview
    parse holds: the parse's admission does not bump the attempt, and both of
    its settlements need a stored original, so a row taken for indexing while
    parsing would keep saying so after both jobs ended.

    `ingestion_warnings` is written like the other fields, only when given; a
    caller that means "none" says so with `clear_ingestion_warnings`, because
    `None` already means "leave it".
    """
    if expected_attempt is not None:
        values: dict[str, Any] = {"status": status}
        if error_message is not None:
            values["error_message"] = error_message
        if vector_document_id is not None:
            values["vector_document_id"] = vector_document_id
        if chunk_count is not None:
            values["chunk_count"] = chunk_count
        if completed_at is not None:
            values["completed_at"] = completed_at
        if ingestion_attempt is not None:
            values["ingestion_attempt"] = ingestion_attempt
        if ingestion_config is not None:
            values["ingestion_config"] = ingestion_config
        if clear_ingestion_warnings:
            values["ingestion_warnings"] = None
        elif ingestion_warnings is not None:
            values["ingestion_warnings"] = ingestion_warnings
        claim = [RAGDocument.id == doc_id, RAGDocument.ingestion_attempt == expected_attempt]
        if only_processing or retrying_stalled:
            claim.append(RAGDocument.status == DocumentStatus.PROCESSING)
        if retrying_stalled:
            # A milestone or settlement since the read makes this retry ineligible.
            claim.append(
                RAGDocument.ingestion_progress.is_(None)
                if stalled_progress is None
                else RAGDocument.ingestion_progress == stalled_progress
            )
        if unless_parsing:
            claim.append(
                or_(
                    RAGDocument.parse_state.is_(None), RAGDocument.parse_state != ParseState.PARSING
                )
            )
        result = await db.execute(
            sql_update(RAGDocument)
            .where(*claim)
            .values(**values)
            .execution_options(synchronize_session="fetch")
        )
        if not result.rowcount:  # ty: ignore[missing-attribute]
            return None
        await db.flush()
        return await db.get(RAGDocument, doc_id)

    doc = await db.get(RAGDocument, doc_id)
    if not doc:
        return None
    doc.status = status
    if error_message is not None:
        doc.error_message = error_message
    if vector_document_id is not None:
        doc.vector_document_id = vector_document_id
    if chunk_count is not None:
        doc.chunk_count = chunk_count
    if completed_at is not None:
        doc.completed_at = completed_at
    if ingestion_attempt is not None:
        doc.ingestion_attempt = ingestion_attempt
    if ingestion_config is not None:
        doc.ingestion_config = ingestion_config
    if clear_ingestion_warnings:
        doc.ingestion_warnings = None
    elif ingestion_warnings is not None:
        doc.ingestion_warnings = ingestion_warnings
    await db.flush()
    return doc


async def record_ingestion_progress(
    db: AsyncSession, doc_id: UUID, snapshot: IngestionProgressSnapshot
) -> bool:
    """Publish a milestone only for an active dispatch and its latest reporting attempt."""
    progress = RAGDocument.ingestion_progress
    dispatch = snapshot["dispatch_attempt"]
    result = await db.execute(
        sql_update(RAGDocument)
        .where(
            RAGDocument.id == doc_id,
            RAGDocument.status == DocumentStatus.PROCESSING,
            RAGDocument.ingestion_attempt == dispatch,
            or_(
                progress.is_(None),
                progress["dispatch_attempt"].as_integer() != dispatch,
                progress["queue_attempt"].as_integer() <= snapshot["queue_attempt"],
            ),
        )
        .values(ingestion_progress=snapshot, updated_at=RAGDocument.updated_at)
        .returning(RAGDocument.id)
    )
    return result.scalar_one_or_none() is not None


async def set_parser_task(
    db: AsyncSession,
    doc_id: UUID,
    *,
    parser_task: dict[str, object] | None,
    expected_attempt: int,
) -> bool:
    """Keep (or clear) the remote parse a document waits on, for one attempt only.

    A conditional `UPDATE ... WHERE ingestion_attempt = ...`, as `update_status`
    does: an attempt a later retry superseded writes nothing. Returns whether a
    row was written.
    """
    result = await db.execute(
        sql_update(RAGDocument)
        .where(RAGDocument.id == doc_id, RAGDocument.ingestion_attempt == expected_attempt)
        .values(parser_task=parser_task)
    )
    await db.flush()
    return bool(result.rowcount)  # ty: ignore[missing-attribute]


async def get_superseded(
    db: AsyncSession,
    *,
    collection_name: str,
    vector_document_id: str,
    keep_id: UUID,
) -> list[RAGDocument]:
    """Rows tracking a vector document that a replacement has just deleted.

    Scoped to one collection because that is what the caller was authorized on.
    `keep_id` is the row doing the replacing, excluded so that this can never
    delete the row whose ingest it is completing - which depends on that row
    already carrying its *new* `vector_document_id` by the time this runs.
    """
    result = await db.execute(
        select(RAGDocument).where(
            RAGDocument.collection_name == collection_name,
            RAGDocument.vector_document_id == vector_document_id,
            RAGDocument.id != keep_id,
        )
    )
    return list(result.scalars().all())


async def discard_failed(
    db: AsyncSession,
    *,
    collection_name: str,
    source_path: str,
    organization_id: UUID | None,
    scope: CollectionScope | None,
) -> int:
    """Drop this file's *failed* attempts in the new row's scope, and count them.

    **The scope, not the name.** A collection name is not unique - two
    organizations, or two bases of one organization, can hold the same name and
    sync the same path - so matching by name and path deleted another tenant's
    failed rows, their error and their retry with them (#2747). `scope` is the
    base the new row is filed under, and the rows retired are the ones that base
    lists (`in_collection_scope`): its own, and its tenant's unfiled ones when it
    takes them - which is how a failure `mark_unindexed` left for the tenant's
    next base on the name is retired by that base's sync. With no base, the new
    row is unfiled and only unfiled rows tagged `organization_id` go, `None`
    matching only rows with no organization.

    A failed parse writes no vectors, so the row it leaves has no
    `vector_document_id` - and `complete_ingestion`'s retirement matches on
    exactly that, which is why a file failing one sync and succeeding the next
    used to leave both rows and inflate the collection's count for good (#996).

    **`ERROR`, not "has no vector id".** Those are not the same set, and treating
    them as one is a race: a `PROCESSING` row belongs to an attempt that is still
    running, and two overlapping ingestions of one source - two manual triggers,
    nothing serialising them - would have the second delete the first's live row.
    The first would then finish, replace the vectors, and find no row to complete,
    leaving one row pointing at deleted vectors and the new vectors tracked by
    nothing. A row left `PROCESSING` by a run that died is a different problem
    with a different fix, and it may describe vectors that exist.

    Matched on `source_path` rather than `filename`, which is the whole reason
    the column exists: `a/readme.md` and `b/readme.md` in one bucket share a
    basename, and matching by name would delete the other file's row.
    """
    where = _failed_attempts(
        collection_name=collection_name,
        source_path=source_path,
        organization_id=organization_id,
        scope=scope,
    )
    result = cast(CursorResult[Any], await db.execute(sql_delete(RAGDocument).where(where)))
    await db.flush()
    return int(result.rowcount or 0)


async def failed_attempt_pictures(
    db: AsyncSession,
    *,
    collection_name: str,
    source_path: str,
    organization_id: UUID | None,
    scope: CollectionScope | None,
) -> list[str]:
    """The stored pictures of the attempts `discard_failed` would drop, read before it does.

    A failed attempt can have described and kept its pictures before its embedding failed.
    """
    return await document_picture_repo.storage_paths_where(
        db,
        _failed_attempts(
            collection_name=collection_name,
            source_path=source_path,
            organization_id=organization_id,
            scope=scope,
        ),
    )


def _failed_attempts(
    *,
    collection_name: str,
    source_path: str,
    organization_id: UUID | None,
    scope: CollectionScope | None,
) -> ColumnElement[bool]:
    """The rows `discard_failed` retires; its docstring says why each condition is there."""
    return and_(
        RAGDocument.collection_name == collection_name,
        in_collection_scope(scope) if scope is not None else _unfiled_of(organization_id),
        RAGDocument.source_path == source_path,
        RAGDocument.status == DocumentStatus.ERROR,
        RAGDocument.vector_document_id.is_(None),
    )


async def get_settled_for_sync_source(
    db: AsyncSession, *, sync_source_id: UUID, scope: CollectionScope
) -> list[RAGDocument]:
    """The settled rows one sync source claims in one collection.

    `PROCESSING` is left out for the reason `discard_failed` gives: such a row
    belongs to an attempt that may still be running, and removing it would
    strand the vectors that attempt is about to write. One a dead run left
    behind is `get_stale_for_sync_source`'s, and settled before this is asked.

    Scoped to the source's *current* collection: rows it claimed in one it was
    repointed away from are that collection's now, and a sync of the new one has
    no business reaching them.
    """
    result = await db.execute(
        select(RAGDocument)
        .join(RAGDocumentClaim, RAGDocumentClaim.rag_document_id == RAGDocument.id)
        .where(
            RAGDocumentClaim.sync_source_id == sync_source_id,
            in_collection_scope(scope),
            RAGDocument.status != DocumentStatus.PROCESSING,
        )
    )
    return list(result.scalars().all())


async def get_stale_for_sync_source(
    db: AsyncSession, *, sync_source_id: UUID, scope: CollectionScope
) -> list[RAGDocument]:
    """The `PROCESSING` rows one sync source left in one collection.

    Asked by a run holding the source's run lock, so none of these belongs to a
    run still going: each is what a worker that died mid-file left, whose
    vectors may or may not have been written. A row with no `source_path` is not
    one a sync opened - `_open_document_row` always gives it one - and is left
    for whoever did. A `PROCESSING` row has one claim, the source that opened
    it: other sources claim a row only once it settles (`claim_listed`,
    `add_claims`, `transfer_claims`), so this never reaches a row another
    source's run may still be writing.
    """
    result = await db.execute(
        select(RAGDocument)
        .join(RAGDocumentClaim, RAGDocumentClaim.rag_document_id == RAGDocument.id)
        .where(
            RAGDocumentClaim.sync_source_id == sync_source_id,
            in_collection_scope(scope),
            RAGDocument.status == DocumentStatus.PROCESSING,
            RAGDocument.source_path.is_not(None),
        )
    )
    return list(result.scalars().all())


async def lock_for_removal(db: AsyncSession, doc_id: UUID) -> RAGDocument | None:
    """The row, locked until this transaction ends, or `None` when it is already gone.

    What makes "is this source the document's last claimant" a decision that
    still holds when the row is deleted. Two sources dropping one document at
    once each saw the other's claim, each withdrew its own, and left a
    document nobody claims and no sync would ever remove; a source claiming it
    meanwhile lost its claim with the row. Each now waits for the other's
    transaction: a claim, whose foreign key takes a share lock on this row, as
    much as a removal.
    """
    result = await db.execute(
        select(RAGDocument)
        .where(RAGDocument.id == doc_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def is_claimed_by_another_source(
    db: AsyncSession, doc_id: UUID, *, sync_source_id: UUID
) -> bool:
    """Whether a source other than this one still claims the document for its collection.

    Only a source still feeding the document's collection counts: one repointed
    elsewhere no longer lists anything here, and its old claim must not keep a
    document no source will ever remove.
    """
    result = await db.execute(
        select(
            exists().where(
                RAGDocumentClaim.rag_document_id == doc_id,
                RAGDocumentClaim.sync_source_id != sync_source_id,
                SyncSource.id == RAGDocumentClaim.sync_source_id,
                RAGDocument.id == RAGDocumentClaim.rag_document_id,
                SyncSource.collection_name == RAGDocument.collection_name,
                KnowledgeBase.id == SyncSource.knowledge_base_id,
                or_(
                    RAGDocument.knowledge_base_id == KnowledgeBase.id,
                    and_(
                        RAGDocument.knowledge_base_id.is_(None),
                        or_(
                            and_(
                                KnowledgeBase.scope == KBScope.APP.value,
                                RAGDocument.organization_id.is_(None),
                                RAGDocument.writer_kind == VectorWriterKind.OPERATOR,
                            ),
                            and_(
                                KnowledgeBase.scope != KBScope.APP.value,
                                KnowledgeBase.organization_id.is_not(None),
                                RAGDocument.organization_id == KnowledgeBase.organization_id,
                            ),
                        ),
                    ),
                ),
            )
        )
    )
    return bool(result.scalar())


async def delete_claim(db: AsyncSession, doc_id: UUID, *, sync_source_id: UUID) -> None:
    """Withdraw one source's claim on a document, leaving the document."""
    await db.execute(
        sql_delete(RAGDocumentClaim).where(
            RAGDocumentClaim.rag_document_id == doc_id,
            RAGDocumentClaim.sync_source_id == sync_source_id,
        )
    )
    await db.flush()


async def add_claims(db: AsyncSession, doc_id: UUID, *, sync_source_ids: set[UUID]) -> None:
    """Claim one document for each of these sources, keeping claims it already has."""
    if not sync_source_ids:
        return
    await db.execute(
        pg_insert(RAGDocumentClaim)
        .values(
            [
                {"rag_document_id": doc_id, "sync_source_id": source}
                for source in sorted(sync_source_ids)
            ]
        )
        .on_conflict_do_nothing()
    )
    await db.flush()


async def get_claimants(db: AsyncSession, doc_ids: list[UUID]) -> set[UUID]:
    """Every source claiming any of these documents."""
    if not doc_ids:
        return set()
    result = await db.execute(
        select(RAGDocumentClaim.sync_source_id)
        .where(RAGDocumentClaim.rag_document_id.in_(doc_ids))
        .distinct()
    )
    return set(result.scalars().all())


# Two bind parameters a pair: well under asyncpg's 32767 whatever a listing holds.
CLAIM_BATCH = 1000

# `rag_documents.filename` is `String(255)`.
FILENAME_LENGTH = 255


async def claim_listed(
    db: AsyncSession,
    *,
    sync_source_id: UUID,
    scope: CollectionScope,
    documents: set[tuple[str, str]],
) -> None:
    """Claim the settled rows tracking these `(source_path, vector_document_id)` pairs.

    A sync that finds a listed file already stored - ingested by another
    source, or skipped as unchanged - opens no row for it, so it held no claim
    on it, and the other source dropping it removed a document this one still
    lists. The pair, not the address alone: the stored document came from the
    ingester's tenant-scoped lookup, so matching its id keeps this to the
    document the sync actually compared, never another tenant's row under a
    shared collection name.

    `FOR KEY SHARE`, so a row another source holds for removal is waited for
    and then skipped once it is gone, rather than failing the claim's foreign
    key and the whole sync with it (`lock_for_removal`).
    """
    pairs = sorted(documents)
    for start in range(0, len(pairs), CLAIM_BATCH):
        await db.execute(
            pg_insert(RAGDocumentClaim)
            .from_select(
                ["rag_document_id", "sync_source_id"],
                select(RAGDocument.id, literal(sync_source_id, PG_UUID(as_uuid=True)))
                .where(
                    in_collection_scope(scope),
                    RAGDocument.status == DocumentStatus.DONE,
                    tuple_(RAGDocument.source_path, RAGDocument.vector_document_id).in_(
                        pairs[start : start + CLAIM_BATCH]
                    ),
                )
                .with_for_update(key_share=True),
            )
            .on_conflict_do_nothing()
        )
    await db.flush()


def storable_filename(name: str) -> bool:
    """Whether `name` fits the filename column: no longer than it, and no NUL byte Postgres text refuses."""
    return len(name) <= FILENAME_LENGTH and "\x00" not in name


async def refresh_names(
    db: AsyncSession,
    *,
    sync_source_id: UUID,
    scope: CollectionScope,
    names: dict[str, str],
) -> list[UUID]:
    """Give the rows a source claims the names the source now reports, by stored document id.

    `names` maps `vector_document_id` to the file's current name. Only rows the
    knowledge base holds and the source claims are touched, and only when the
    name differs, so an unchanged folder writes nothing. A name longer than the
    column is left out: renaming a row to it would fail the statement, and the
    sync's own ingest path refuses such a file for the same reason. So is a name
    with a NUL byte, which Postgres text cannot hold (`storable_filename`).

    Returns:
        The rows that were renamed.
    """
    changed: list[UUID] = []
    pairs = sorted((doc, name) for doc, name in names.items() if storable_filename(name))
    for start in range(0, len(pairs), CLAIM_BATCH):
        renamed = values(column("doc", String), column("name", String), name="renamed").data(
            pairs[start : start + CLAIM_BATCH]
        )
        rows = await db.scalars(
            sql_update(RAGDocument)
            .where(
                RAGDocument.vector_document_id == renamed.c.doc,
                in_collection_scope(scope),
                RAGDocument.filename.is_distinct_from(renamed.c.name),
                exists().where(
                    RAGDocumentClaim.rag_document_id == RAGDocument.id,
                    RAGDocumentClaim.sync_source_id == sync_source_id,
                ),
            )
            .values(filename=renamed.c.name)
            .returning(RAGDocument.id)
            .execution_options(synchronize_session=False)
        )
        changed += rows.all()
    await db.flush()
    return changed


async def transfer_claims(db: AsyncSession, *, from_ids: list[UUID], to_id: UUID) -> None:
    """Copy the claims on `from_ids` onto `to_id`, before the rows they were on are deleted."""
    if not from_ids:
        return
    await db.execute(
        pg_insert(RAGDocumentClaim)
        .from_select(
            ["rag_document_id", "sync_source_id"],
            select(literal(to_id, PG_UUID(as_uuid=True)), RAGDocumentClaim.sync_source_id)
            .where(RAGDocumentClaim.rag_document_id.in_(from_ids))
            .distinct(),
        )
        .on_conflict_do_nothing()
    )
    await db.flush()


async def get_tracked_vector_ids(
    db: AsyncSession, *, scope: CollectionScope, vector_document_ids: set[str]
) -> set[str]:
    """Which of these stored documents a row of the collection points at."""
    if not vector_document_ids:
        return set()
    result = await db.execute(
        select(RAGDocument.vector_document_id).where(
            in_collection_scope(scope),
            RAGDocument.vector_document_id.in_(vector_document_ids),
        )
    )
    return {str(value) for value in result.scalars().all() if value}


async def delete(db: AsyncSession, doc_id: UUID) -> bool:
    """Delete a RAG document by ID."""
    doc = await db.get(RAGDocument, doc_id)
    if not doc:
        return False
    await db.delete(doc)
    await db.flush()
    return True


async def counts_by_scope(
    db: AsyncSession, *, scopes: Sequence[CollectionScope]
) -> dict[UUID, CollectionCounts]:
    """How much each knowledge base actually holds, in one statement, keyed by base.

    One statement rather than a call per base: this feeds a listing, and the
    per-collection alternative (`GET /rag/collections/{name}/info`) asks the
    vector store once per row - twenty collections, twenty round trips, to
    render one page. Each base is one aggregate over :func:`in_collection_scope`,
    the rows its document listing shows, joined with `UNION ALL`: grouped by the
    collection's name, an app base and an organization's base sharing it each
    reported the other's documents (#2486). A row can fall in two scopes - two
    bases of one organization sharing a name - and counts in each.

    Counted from `rag_documents` rather than from the vectors, and the
    difference is the point. This table is what the upload wrote, so a document
    still parsing and a document that failed both appear here and neither has a
    vector yet. A count taken from the vector store would show a collection
    someone just uploaded to as empty, which is the one moment they are looking.

    A base holding no rows is absent from the result rather than present as
    zero, so callers read it with a default.
    """
    if not scopes:
        return {}
    per_base = [
        select(
            literal(scope.knowledge_base_id, PG_UUID(as_uuid=True)).label("kb_id"),
            func.count().label("documents"),
            func.coalesce(func.sum(RAGDocument.chunk_count), 0).label("chunks"),
            func.count().filter(RAGDocument.status == DocumentStatus.DONE).label("indexed"),
            func.array_agg(func.distinct(func.lower(RAGDocument.filetype))).label("file_types"),
            func.count().filter(RAGDocument.status == DocumentStatus.ERROR).label("failed"),
        )
        .where(in_collection_scope(scope))
        .having(func.count() > 0)
        for scope in dict.fromkeys(scopes)
    ]
    result = await db.execute(union_all(*per_base))
    return {
        kb_id: CollectionCounts(
            documents=int(documents),
            chunks=int(chunks),
            indexed=int(indexed),
            file_types=tuple(sorted(file_types)),
            failed=int(failed),
        )
        for kb_id, documents, chunks, indexed, file_types, failed in result.all()
    }


async def ingestion_counts(db: AsyncSession, *, scope: CollectionScope) -> IngestionCounts:
    """How many of the documents a scope holds are processing, indexed or failed.

    Scoped by :func:`in_collection_scope`, as the listing is. Counted on the
    name alone, another tenant's upload still processing would hold this
    collection at `indexing` (#2486).
    """
    return await _count_by_status(db, in_collection_scope(scope))


async def ingestion_counts_for_kb(db: AsyncSession, kb_id: UUID) -> IngestionCounts:
    """How many of one knowledge base's documents are processing, indexed or failed.

    The rows `get_for_kb` lists, so the counts agree with the base's own document
    list even when another base shares its collection name.
    """
    return await _count_by_status(db, RAGDocument.knowledge_base_id == kb_id)


async def _count_by_status(db: AsyncSession, scope: ColumnElement[bool]) -> IngestionCounts:
    """One aggregate with a `FILTER` per status over the rows `scope` selects."""
    result = await db.execute(
        select(
            func.count().filter(RAGDocument.status == DocumentStatus.PROCESSING),
            func.count().filter(RAGDocument.status == DocumentStatus.DONE),
            func.count().filter(RAGDocument.status == DocumentStatus.ERROR),
            func.count().filter(RAGDocument.parse_state == ParseState.PARSING),
        ).where(scope)
    )
    processing, indexed, failed, parsing = result.one()
    return IngestionCounts(
        processing=int(processing), indexed=int(indexed), failed=int(failed), parsing=int(parsing)
    )


async def delete_by_collection(db: AsyncSession, collection_name: str) -> list[str]:
    """Delete a collection's document rows, returning their stored file paths.

    Keyed on `collection_name`, so it removes every knowledge base's rows for
    that physical collection, in every organization. Only for `rag-drop` of a
    name no base holds, an operator's command, under the teardown lock. A base
    goes by `delete_by_knowledge_base` and the unfiled rows of its own tenant,
    even as the last holder: another tenant's rows are not its to delete (#913,
    #2560, #2568). The returned `storage_path`s are the uploads the caller still
    has to unlink; a `NULL` one (nothing was stored) is dropped. The bulk delete
    used to return only a rowcount, so the files were orphaned on disk (#1265).
    """
    where = RAGDocument.collection_name == collection_name
    pictures = await document_picture_repo.storage_paths_where(db, where)
    result = await db.execute(
        sql_delete(RAGDocument)
        .where(where)
        .returning(RAGDocument.storage_path, RAGDocument.parsed_content_path)
    )
    await db.flush()
    return [path for row in result.all() for path in row if path] + pictures


async def delete_by_knowledge_base(db: AsyncSession, kb_id: UUID) -> list[str]:
    """Delete a knowledge base's document rows, returning the stored file paths.

    Keyed on `knowledge_base_id`, not `collection_name`: when two tenants back
    onto one physical collection (collection_name is not tenant-unique, #913),
    this removes only the rows belonging to the KB being torn down and leaves the
    other tenant's alone. The returned `storage_path`s are the uploads the caller
    still has to delete from storage - a `NULL` one (nothing was stored) is
    dropped from the list (#1116).
    """
    return (await delete_by_knowledge_base_with_vectors(db, kb_id)).storage_paths


@dataclass(frozen=True)
class DeletedDocuments:
    """What deleted document rows leave behind outside the database."""

    storage_paths: list[str]
    vector_document_ids: list[str]


async def delete_by_knowledge_base_with_vectors(db: AsyncSession, kb_id: UUID) -> DeletedDocuments:
    """`delete_by_knowledge_base`, also returning the deleted rows' vector document ids.

    For a base that is kept: its chunks are removed by these ids rather than by
    the base's, which a document uploaded after the delete is filed under too
    (#2560). Taken from the delete itself, so a row updated between a read and
    the delete cannot be missed. A row whose ingest never completed has none.
    """
    return await _delete_returning(db, RAGDocument.knowledge_base_id == kb_id)


async def delete_with_vectors(db: AsyncSession, doc_id: UUID) -> DeletedDocuments:
    """Delete one document row, returning its stored file and vector document id.

    Read from the delete itself rather than the loaded row: under READ COMMITTED a
    `DELETE` that waited on a settlement's row lock re-reads the committed row, so
    a vector id recorded after the caller loaded it is still returned (#2565).
    """
    return await _delete_returning(db, RAGDocument.id == doc_id)


async def tracks_vector_document(
    db: AsyncSession, doc_id: UUID, *, vector_document_id: str
) -> bool:
    """Whether the row still tracks this vector document, bypassing the identity map."""
    statement = select(RAGDocument.id).where(
        RAGDocument.id == doc_id, RAGDocument.vector_document_id == vector_document_id
    )
    return await db.scalar(statement) is not None


async def is_parsing(db: AsyncSession, doc_id: UUID) -> bool:
    """Whether a preview parse holds the row now, read past the session's identity map."""
    state = await db.scalar(select(RAGDocument.parse_state).where(RAGDocument.id == doc_id))
    return state == ParseState.PARSING


async def processing_among(db: AsyncSession, doc_ids: Sequence[UUID]) -> set[UUID]:
    """Which of these documents a job may yet parse: `processing`, or a preview parse queued.

    A previewed upload stays `stored` while its `parse-document` job waits, so
    its scratch copy is protected by `parse_state` rather than by the status.
    """
    result = await db.execute(
        select(RAGDocument.id).where(
            RAGDocument.id.in_(doc_ids),
            or_(
                RAGDocument.status == DocumentStatus.PROCESSING,
                RAGDocument.parse_state == ParseState.PARSING,
            ),
        )
    )
    return set(result.scalars().all())


async def delete_unfiled_with_vectors(db: AsyncSession, scope: CollectionScope) -> DeletedDocuments:
    """Delete the unfiled rows a base takes under its name - its tenant's.

    For a base torn down when no other base of its tenant on the name takes these
    rows: on a kept table, or as the last holder before its table is dropped. Left
    behind, a kept default would go on listing and serving them, and a deleted
    base's would come back with the tenant's next base on the name (#2560,
    #2568). Only for a scope that `takes_unfiled`; the caller decides that.
    """
    return await _delete_returning(
        db,
        and_(RAGDocument.collection_name == scope.collection_name, _taken_unfiled(scope)),
    )


async def holds_unfiled_outside(db: AsyncSession, *, collection_name: str, tenant: UUID) -> bool:
    """Whether the name holds unfiled rows of another tenant that describe chunks.

    Unfiled is filed under no base: `rag-ingest`, a sync with no base, a base
    since deleted. Another tenant's is tagged with any organization but
    `tenant`, or with none. A failed row with no vector id describes no chunk -
    `mark_unindexed` leaves those when a table is dropped - so it is left out:
    nothing of it is lost if the name's table goes again.
    """
    describes_chunks = or_(
        RAGDocument.status != DocumentStatus.ERROR,
        RAGDocument.vector_document_id.is_not(None),
    )
    result = await db.execute(
        select(
            exists().where(
                RAGDocument.collection_name == collection_name,
                RAGDocument.knowledge_base_id.is_(None),
                RAGDocument.organization_id.is_distinct_from(tenant),
                describes_chunks,
            )
        )
    )
    return bool(result.scalar())


# A chunk's `metadata` column in a `rag_<name>` table, which no model maps.
_CHUNK_METADATA = column("metadata", JSONB)


async def table_holds_chunks_outside(
    db: AsyncSession, *, collection_name: str, tenant: UUID
) -> bool:
    """Whether the name's vector table holds a chunk tagged other than `tenant`.

    For a name no base holds, where every chunk is unowned: one with no tag, or
    another organization's, is not this tenant's to adopt. A table that does not
    exist holds nothing. No index serves `IS DISTINCT FROM` (the tag's is a hash
    index), so a table holding only the caller's chunks is scanned to the end;
    asked only when a name no base holds is claimed, which is rare.
    """
    return await _table_holds(
        db,
        collection_name,
        _CHUNK_METADATA["organization_id"].astext.is_distinct_from(str(tenant)),
    )


async def table_holds_unfiled_outside(db: AsyncSession, scope: CollectionScope) -> bool:
    """Whether the base's table holds an unfiled chunk the base does not take.

    For the last holder of a name, whose caller has no authority over such a chunk:
    `rag-ingest` and the CLI syncs write them into a held name, the syncs with no
    tracking row, so the table is asked rather than the rows (#2747). The answer
    covers every such write in flight: each holds the name through its commit, and
    one that comes later finds the reservation, the kept table or a free name. A filed one
    is never in the way: with no other base on the name it is the base's own, or
    a deleted base's awaiting its purge. A name from before a naming rule cannot
    be asked about, and refusing here would make its base impossible to delete.
    Nothing is lost by answering no: the store refuses to drop that name's table.
    """
    try:
        validate_collection_name(scope.collection_name, metadata=Base.metadata)
    except BadRequestError:
        logger.warning("Not probing the table of legacy name %s", scope.collection_name)
        return False
    outside = _CHUNK_METADATA["knowledge_base_id"].astext.is_(None)
    if scope.takes_unfiled:
        tenant = None if scope.tenant is None else str(scope.tenant)
        taken = _CHUNK_METADATA["organization_id"].astext.is_not_distinct_from(tenant)
        if scope.operator_unfiled_only:
            taken = and_(
                taken,
                _CHUNK_METADATA["writer_kind"].astext.is_not_distinct_from(
                    VectorWriterKind.OPERATOR
                ),
            )
        outside = and_(outside, ~taken)
    return await _table_holds(db, scope.collection_name, outside)


async def _table_holds(
    db: AsyncSession, collection_name: str, matching: ColumnElement[bool]
) -> bool:
    """Whether the name's vector table holds a chunk `matching` selects.

    A table that does not exist holds nothing. The name is validated first: a
    name colliding with a model's table would otherwise reach that table.
    """
    validate_collection_name(collection_name, metadata=Base.metadata)
    name = f"{VECTOR_TABLE_PREFIX}{collection_name}"
    if await db.scalar(select(func.to_regclass(f"public.{name}"))) is None:
        return False
    runtime = table(name, schema="public")
    result = await db.execute(select(exists().select_from(runtime).where(matching)))
    return bool(result.scalar())


UNINDEXED_BY_DROP = (
    "The collection's search index was dropped with the last knowledge base on its "
    "name. Upload the document again, or sync its source, to index it again."
)


async def mark_unindexed(db: AsyncSession, collection_name: str) -> None:
    """Fail the unfiled rows left under a name whose table is about to be dropped.

    For the last holder's teardown, after it has deleted its own rows and its
    tenant's unfiled ones: what is left is another tenant's, kept because the
    caller holds no authority over it, but its chunks go with the dropped table.
    Left `DONE`, its tenant's next base on the name would list it as indexed with
    nothing behind it. As `ERROR` with no vector id it lists as failed, saying an
    upload has to be made again, and a sync retires it with `discard_failed`
    (#2568). `retry_ingestion` refuses it, being filed under no base, which also
    keeps it from returning to `PROCESSING` under a stale attempt's write.

    A row still being ingested is failed too, under `FOR UPDATE` first: that waits
    out anything holding the row `FOR KEY SHARE` (`hold_for_vector_write`), though
    a chunk write holds the name as well and has committed by now if it began. The
    bumped attempt makes that ingest's settlement stale, and a write that reaches
    its hold after this commits finds the row no longer `PROCESSING` and is
    refused, rather than recreating the dropped table. A row already failed
    keeps its attempt but loses its index metadata too: a failed retry can still
    name the version an earlier attempt indexed, and its chunks go with the table.
    """
    left = and_(
        RAGDocument.collection_name == collection_name,
        RAGDocument.knowledge_base_id.is_(None),
    )
    await db.execute(select(RAGDocument.id).where(left).with_for_update())
    await db.execute(
        sql_update(RAGDocument)
        .where(left)
        .values(
            status=DocumentStatus.ERROR,
            error_message=UNINDEXED_BY_DROP,
            vector_document_id=None,
            chunk_count=0,
            ingestion_attempt=case(
                (
                    RAGDocument.status != DocumentStatus.ERROR,
                    RAGDocument.ingestion_attempt + 1,
                ),
                else_=RAGDocument.ingestion_attempt,
            ),
        )
    )
    await db.flush()


async def _delete_returning(db: AsyncSession, where: ColumnElement[bool]) -> DeletedDocuments:
    # Read first: the picture rows go with their documents, and their paths with
    # them. The documents are locked before the read, so an ingestion keeping a
    # picture either committed it already and is read here, or waits on its
    # parent's key and fails once the parent is gone, before its bytes are saved.
    await db.execute(select(RAGDocument.id).where(where).with_for_update())
    pictures = await document_picture_repo.storage_paths_where(db, where)
    result = await db.execute(
        sql_delete(RAGDocument)
        .where(where)
        .returning(
            RAGDocument.storage_path,
            RAGDocument.parsed_content_path,
            RAGDocument.vector_document_id,
        )
    )
    await db.flush()
    rows = result.all()
    return DeletedDocuments(
        storage_paths=[
            *(path for original, parsed, _ in rows for path in (original, parsed) if path),
            *pictures,
        ],
        vector_document_ids=[doc_id for _, _, doc_id in rows if doc_id],
    )


async def stored_vector_ids_at_clear(
    db: AsyncSession, kb: KnowledgeBase, *, takes_unfiled: bool = False
) -> list[str]:
    """Snapshot all committed vector documents while the caller holds the base FOR UPDATE.

    A vector insert holds KEY SHARE on this base through its commit. Taking the
    snapshot under the conflicting clear lock therefore includes inserts whose
    tracking row has not recorded its vector id yet, while excluding later uploads.
    `takes_unfiled` includes the tenant-only chunks this clear exclusively owns,
    such as CLI writes into an app-scoped default.
    """
    validate_collection_name(kb.collection_name, metadata=Base.metadata)
    name = f"{VECTOR_TABLE_PREFIX}{kb.collection_name}"
    if await db.scalar(select(func.to_regclass(f"public.{name}"))) is None:
        return []
    document_id = column("parent_doc_id", String())
    metadata = column("metadata", JSONB)
    runtime = table(name, document_id, metadata, schema="public")
    owned = metadata["knowledge_base_id"].astext == str(kb.id)
    if takes_unfiled:
        tenant = str(kb.vector_tenant) if kb.vector_tenant is not None else None
        unfiled = and_(
            metadata["knowledge_base_id"].astext.is_(None),
            metadata["organization_id"].astext == tenant,
        )
        if kb.vector_scope.operator_unfiled_only:
            unfiled = and_(unfiled, metadata["writer_kind"].astext == VectorWriterKind.OPERATOR)
        owned = or_(owned, unfiled)
    result = await db.scalars(select(document_id).select_from(runtime).where(owned).distinct())
    return list(result.all())


async def hold_for_vector_write(
    db: AsyncSession,
    document_id: UUID,
    *,
    collection: str,
    knowledge_base_id: UUID | None,
    refresh: tuple[str, int] | None = None,
    expected_attempt: int | None = None,
) -> VectorWriterKind | None:
    """Hold the tracking row through the chunk commit, or refuse a cleared document.

    The base lock alone cannot reject a stale insert after a default was cleared:
    its base survives. The tracking row does not, and its KEY SHARE conflicts
    with the clear's delete. Acquire after the base lock, matching teardown order.
    Every write targets the row its own attempt opened as `PROCESSING`, so a row
    in any other state refuses it: a last holder's teardown fails another
    tenant's rows under the name it drops (`mark_unindexed`, #2568).
    """
    statement = select(RAGDocument.writer_kind).where(
        RAGDocument.id == document_id,
        RAGDocument.collection_name == collection,
        RAGDocument.knowledge_base_id == knowledge_base_id,
        RAGDocument.status == DocumentStatus.PROCESSING,
    )
    if refresh is not None:
        # Serialize in-place replacements and keep the attempt current until
        # the new chunks commit. A duplicate upload owns its own vector id.
        vector_id, attempt = refresh
        statement = statement.where(
            RAGDocument.vector_document_id == vector_id,
            RAGDocument.ingestion_attempt == attempt,
        )
    if expected_attempt is not None:
        statement = statement.where(RAGDocument.ingestion_attempt == expected_attempt)
    # A dispatch-scoped write must also exclude a concurrent attempt bump.
    result = await db.execute(
        statement.with_for_update(
            read=refresh is None, key_share=refresh is not None or expected_attempt is None
        )
    )
    kind = result.scalar_one_or_none()
    return VectorWriterKind(kind) if kind is not None else None


@dataclass(frozen=True)
class UnfiledProvenanceCounts:
    """Aggregate global unfiled origins; no content or user identifiers."""

    operator: int
    document: int
    legacy_unknown: int
    confirmable: int
    tracked_operator: int = 0
    tracked_document: int = 0
    tracked_legacy_unknown: int = 0
    tracked_confirmable: int = 0


# A missing owner is never proof of an operator. A known tracking row also
# protects old chunks whose metadata has not yet recorded their document origin.
_CONFIRMABLE_UNFILED = """
    metadata->>'organization_id' IS NULL
    AND metadata->>'knowledge_base_id' IS NULL
    AND (metadata->>'writer_kind' IS NULL OR metadata->>'writer_kind' = 'legacy_unknown')
    AND NOT EXISTS (
        SELECT 1 FROM rag_documents docs
        WHERE docs.collection_name = :collection
          AND docs.vector_document_id = chunks.parent_doc_id
          AND (docs.writer_kind <> 'legacy_unknown'
               OR docs.knowledge_base_id IS NOT NULL OR docs.organization_id IS NOT NULL
               OR docs.initiated_by_user_id IS NOT NULL)
    )
"""


async def unfiled_provenance_counts(
    db: AsyncSession, collection_name: str
) -> UnfiledProvenanceCounts:
    """Audit a single operator-selected collection without needing an embedder."""
    validate_collection_name(collection_name, metadata=Base.metadata)
    tracked = (
        await db.execute(
            select(
                func.count().filter(RAGDocument.writer_kind == VectorWriterKind.OPERATOR),
                func.count().filter(RAGDocument.writer_kind == VectorWriterKind.DOCUMENT),
                func.count().filter(RAGDocument.writer_kind == VectorWriterKind.LEGACY_UNKNOWN),
                func.count().filter(
                    RAGDocument.writer_kind == VectorWriterKind.LEGACY_UNKNOWN,
                    RAGDocument.initiated_by_user_id.is_(None),
                ),
            ).where(RAGDocument.collection_name == collection_name, _unfiled_of(None))
        )
    ).one()
    name = f"{VECTOR_TABLE_PREFIX}{collection_name}"
    if await db.scalar(select(func.to_regclass(f"public.{name}"))) is None:
        return UnfiledProvenanceCounts(0, 0, 0, 0, *tracked)
    result = await db.execute(
        text(
            f"""SELECT
                count(*) FILTER (WHERE metadata->>'writer_kind' = 'operator'),
                count(*) FILTER (WHERE metadata->>'writer_kind' = 'document'),
                count(*) FILTER (WHERE metadata->>'writer_kind' IS DISTINCT FROM 'operator'
                                  AND metadata->>'writer_kind' IS DISTINCT FROM 'document'),
                count(*) FILTER (WHERE {_CONFIRMABLE_UNFILED})
            FROM public.{name} AS chunks
            WHERE metadata->>'organization_id' IS NULL
              AND metadata->>'knowledge_base_id' IS NULL"""  # noqa: S608 - validated identifier
        ),
        {"collection": collection_name},
    )
    operator, document, unknown, confirmable = result.one()
    return UnfiledProvenanceCounts(operator, document, unknown, confirmable, *tracked)


async def confirm_operator_unfiled(db: AsyncSession, collection_name: str) -> int:
    """Confirm unknown global chunks only; caller holds the ingestion-name lock.

    The tracking rows are held before runtime writes, in ingestion/teardown order.
    A tracked write reads its persisted origin under its own hold, so an ingestion
    that parsed before this confirmation cannot later overwrite the decision.
    """
    validate_collection_name(collection_name, metadata=Base.metadata)
    name = f"{VECTOR_TABLE_PREFIX}{collection_name}"
    await db.execute(
        select(RAGDocument.id)
        .where(RAGDocument.collection_name == collection_name)
        .with_for_update()
    )
    count = 0
    if await db.scalar(select(func.to_regclass(f"public.{name}"))) is not None:
        result = await db.execute(
            text(
                f"""WITH confirmed AS (
                    UPDATE public.{name} AS chunks
                    SET metadata = jsonb_set(coalesce(metadata, '{{}}'::jsonb), '{{writer_kind}}', '"operator"'::jsonb)
                    WHERE {_CONFIRMABLE_UNFILED} RETURNING 1
                ) SELECT count(*) FROM confirmed"""  # noqa: S608 - validated identifier
            ),
            {"collection": collection_name},
        )
        count = result.scalar_one()
    await db.execute(
        sql_update(RAGDocument)
        .where(
            RAGDocument.collection_name == collection_name,
            _unfiled_of(None),
            RAGDocument.initiated_by_user_id.is_(None),
            RAGDocument.writer_kind == VectorWriterKind.LEGACY_UNKNOWN,
        )
        .values(writer_kind=VectorWriterKind.OPERATOR)
    )
    await db.flush()
    return count


async def portable_page(
    db: AsyncSession, *, scope: CollectionScope, after: UUID | None = None, limit: int = 100
) -> list[RAGDocument]:
    """Stable, bounded document metadata for a base's authorized export."""
    statement = select(RAGDocument).where(in_collection_scope(scope))
    if after is not None:
        statement = statement.where(RAGDocument.id > after)
    result = await db.execute(statement.order_by(RAGDocument.id).limit(limit))
    return list(result.scalars())


async def portable_unchanged(db: AsyncSession, *, document: RAGDocument) -> bool:
    """Fence content staged outside SQL against concurrent retry, removal or replacement."""
    return bool(
        await db.scalar(
            select(
                exists().where(
                    RAGDocument.id == document.id,
                    RAGDocument.status == document.status,
                    RAGDocument.ingestion_attempt == document.ingestion_attempt,
                    RAGDocument.vector_document_id == document.vector_document_id,
                    RAGDocument.storage_path == document.storage_path,
                    RAGDocument.parsed_content_path == document.parsed_content_path,
                    RAGDocument.updated_at == document.updated_at,
                )
            )
        )
    )
