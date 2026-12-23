"""Documents a knowledge base holds in several editions (PostgreSQL async).

Every write here is made under the base's `knowledge_base_repo.hold_for_editions`
lock, taken before any group or document row: one order, the one a teardown uses.
"""

import typing
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Integer,
    String,
    and_,
    cast,
    column,
    exists,
    func,
    or_,
    select,
    text,
    values,
)
from sqlalchemy import delete as sql_delete
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.rag_document import RAGDocument
from app.db.models.rag_document_group import RAGDocumentGroup
from app.db.vector_tables import VectorScope, VectorWriterKind
from app.services.rag.editions import GroupedFile, KnownDocument

_NAME_KEY = "rag_document_groups_knowledge_base_id_name_key"
_BATCH = 1000
"""Rows per `VALUES` list, well under the driver's 32,767 bind parameters."""


@dataclass(frozen=True)
class EditionFile:
    """What grouping reads of one tracked file."""

    id: UUID
    filename: str
    source_path: str | None
    vector_document_id: str | None
    chunk_count: int
    added_at: datetime
    group_id: UUID | None
    label: str | None
    position: int | None
    decided_by: str | None
    is_duplicate: bool


@dataclass(frozen=True)
class Place:
    """Where a file stands: an edition of a document, or in no group."""

    group_id: UUID | None
    label: str | None
    position: int | None
    decided_by: str | None
    """Null puts the file back among those nobody has decided about."""
    is_duplicate: bool = False
    """Whether it says what another file at its place says, and need not be searched."""


type _Members = tuple[
    UUID,
    str,
    list[str],
    list[str],
    list[int],
    list[str],
    list[str | None],
    list[datetime],
    list[bool],
]
"""A document's id and name, and then its files column by column."""


async def files_of(db: AsyncSession, knowledge_base_id: UUID) -> list[EditionFile]:
    """Every file filed under this base, oldest first, read past the identity map."""
    rows = await db.execute(
        select(
            RAGDocument.id,
            RAGDocument.filename,
            RAGDocument.source_path,
            RAGDocument.vector_document_id,
            RAGDocument.chunk_count,
            RAGDocument.created_at,
            RAGDocument.document_group_id,
            RAGDocument.edition_label,
            RAGDocument.edition_position,
            RAGDocument.edition_decided_by,
            RAGDocument.edition_is_duplicate,
        )
        .where(RAGDocument.knowledge_base_id == knowledge_base_id)
        .order_by(RAGDocument.created_at, RAGDocument.id)
    )
    return [EditionFile(*row) for row in rows]


async def names_of(db: AsyncSession, knowledge_base_id: UUID) -> dict[UUID, str]:
    """The base's documents by id, each with its name."""
    rows = await db.execute(
        select(RAGDocumentGroup.id, RAGDocumentGroup.name).where(
            RAGDocumentGroup.knowledge_base_id == knowledge_base_id
        )
    )
    return {row.id: row.name for row in rows}


async def searchable_editions(
    db: AsyncSession, *, collection_name: str, knowledge_base_ids: Sequence[UUID]
) -> list[GroupedFile]:
    """The grouped files of these bases that have searchable chunks.

    A file has them once it names its vector document, whatever its status says:
    retrying the pictures of an indexed file sets it back to `processing` while its
    chunks go on answering. Asked by every search, so it is one lookup in the
    index over grouped files, which is empty where nobody grouped any, and one row
    per document rather than per file. A document with one searchable file leaves
    nothing out and is not read, and a base with editions switched off has none.
    """
    rows = await db.execute(
        select(
            RAGDocumentGroup.id,
            RAGDocumentGroup.name,
            func.array_agg(RAGDocument.vector_document_id),
            func.array_agg(RAGDocument.edition_label),
            func.array_agg(RAGDocument.edition_position),
            func.array_agg(RAGDocument.filename),
            func.array_agg(RAGDocument.source_path),
            func.array_agg(RAGDocument.created_at),
            func.array_agg(RAGDocument.edition_is_duplicate),
        )
        .join(RAGDocumentGroup, RAGDocumentGroup.id == RAGDocument.document_group_id)
        .join(KnowledgeBase, KnowledgeBase.id == RAGDocumentGroup.knowledge_base_id)
        .where(
            KnowledgeBase.editions_enabled,
            RAGDocument.knowledge_base_id.in_(knowledge_base_ids),
            RAGDocument.document_group_id.is_not(None),
            RAGDocument.collection_name == collection_name,
            RAGDocument.vector_document_id.is_not(None),
        )
        .group_by(RAGDocumentGroup.id)
        .having(func.count() > 1)
    )
    # Never null: a grouped row has a label and a position by the table's own check.
    documents = typing.cast("Sequence[_Members]", rows.all())
    return [
        GroupedFile(vector_id, group_id, name, label, position, filename, source, added, duplicate)
        for group_id, name, ids, labels, positions, filenames, sources, times, duplicates in documents
        for vector_id, label, position, filename, source, added, duplicate in zip(
            ids, labels, positions, filenames, sources, times, duplicates, strict=True
        )
    ]


async def places_of(db: AsyncSession, group_ids: Collection[UUID]) -> dict[UUID, list[int]]:
    """The places each of these documents has files at, first to last: its editions."""
    rows = await db.execute(
        select(RAGDocument.document_group_id, RAGDocument.edition_position)
        .where(RAGDocument.document_group_id.in_(group_ids))
        .distinct()
        .order_by(RAGDocument.edition_position)
    )
    places: dict[UUID, list[int]] = {group_id: [] for group_id in group_ids}
    # Never null: the group is one that was asked for, and its files have a place.
    for group_id, position in typing.cast("Sequence[tuple[UUID, int]]", rows.all()):
        places[group_id].append(position)
    return places


async def known_documents(
    db: AsyncSession, *, collection_name: str, scope: VectorScope
) -> list[KnownDocument]:
    """The files with searchable chunks that a search under `scope` reads, oldest first.

    The rule the store applies to chunks, asked of the rows that track them: a base
    holds the files filed under it, and the unfiled ones of its tenant when it
    takes those.
    """
    tenant = (
        RAGDocument.organization_id.is_(None)
        if scope.tenant is None
        else RAGDocument.organization_id == scope.tenant
    )
    unfiled = and_(tenant, RAGDocument.knowledge_base_id.is_(None))
    if scope.operator_unfiled_only:
        unfiled = and_(unfiled, RAGDocument.writer_kind == VectorWriterKind.OPERATOR)
    if scope.knowledge_base_id is None:
        read = unfiled if scope.operator_unfiled_only else tenant
    else:
        read = RAGDocument.knowledge_base_id.in_(
            (scope.knowledge_base_id, *scope.additional_knowledge_base_ids)
        )
        if scope.takes_unfiled:
            read = or_(read, unfiled)
    rows = await db.execute(
        select(
            RAGDocument.vector_document_id,
            RAGDocument.filename,
            RAGDocument.created_at,
            RAGDocument.source_path,
            RAGDocumentGroup.id,
            RAGDocumentGroup.name,
            RAGDocument.edition_label,
            RAGDocument.edition_position,
            RAGDocument.edition_is_duplicate,
        )
        .outerjoin(
            RAGDocumentGroup,
            and_(
                RAGDocumentGroup.id == RAGDocument.document_group_id,
                # With editions switched off, every file is a document of its own.
                exists().where(
                    KnowledgeBase.id == RAGDocumentGroup.knowledge_base_id,
                    KnowledgeBase.editions_enabled,
                ),
            ),
        )
        .where(
            RAGDocument.collection_name == collection_name,
            RAGDocument.vector_document_id.is_not(None),
            read,
        )
        .order_by(RAGDocument.created_at, RAGDocument.id)
    )
    return [
        KnownDocument(vector_id, name, added, source, group_id, group_name, label, position, twin)
        if group_id is not None
        else KnownDocument(vector_id, name, added, source)
        for vector_id, name, added, source, group_id, group_name, label, position, twin in rows
        if vector_id is not None
    ]


async def lock_files(db: AsyncSession, document_ids: Sequence[UUID]) -> None:
    """Hold these files until the transaction ends, in id order, so none changes or goes."""
    await db.execute(
        select(RAGDocument.id)
        .where(RAGDocument.id.in_(document_ids))
        .order_by(RAGDocument.id)
        .with_for_update(key_share=True)
    )


async def create(
    db: AsyncSession, *, knowledge_base_id: UUID, name: str, group_id: UUID | None = None
) -> RAGDocumentGroup:
    """Start a document that files can be editions of."""
    group = RAGDocumentGroup(id=group_id or uuid4(), knowledge_base_id=knowledge_base_id, name=name)
    db.add(group)
    await db.flush()
    return group


async def rename(db: AsyncSession, names: Mapping[UUID, str]) -> None:
    """Rename groups, which may swap names whichever batch each of them is in."""
    pairs = list(names.items())
    if len(pairs) > _BATCH:
        # Checked once all batches are written rather than after each of them.
        await db.execute(text(f"SET CONSTRAINTS {_NAME_KEY} DEFERRED"))
    for start in range(0, len(pairs), _BATCH):
        renamed = values(
            column("id", PG_UUID(as_uuid=True)), column("name", String), name="renamed"
        ).data(pairs[start : start + _BATCH])
        await db.execute(
            sql_update(RAGDocumentGroup)
            .where(RAGDocumentGroup.id == renamed.c.id)
            .values(name=renamed.c.name)
            .execution_options(synchronize_session=False)
        )
    if len(pairs) > _BATCH:
        await db.execute(text(f"SET CONSTRAINTS {_NAME_KEY} IMMEDIATE"))


async def delete(db: AsyncSession, group_ids: Sequence[UUID]) -> None:
    """Delete groups. The files still in one are let go, in no group."""
    await db.execute(sql_delete(RAGDocumentGroup).where(RAGDocumentGroup.id.in_(group_ids)))


async def place(db: AsyncSession, places: Mapping[UUID, Place]) -> None:
    """Write where these files stand."""
    rows = [
        (doc, place.group_id, place.label, place.position, place.decided_by, place.is_duplicate)
        for doc, place in places.items()
    ]
    for start in range(0, len(rows), _BATCH):
        placed = values(
            column("id", PG_UUID(as_uuid=True)),
            column("group_id", PG_UUID(as_uuid=True)),
            column("label", String),
            column("position", Integer),
            column("decided_by", String),
            column("is_duplicate", Boolean),
            name="placed",
        ).data(rows[start : start + _BATCH])
        await db.execute(
            sql_update(RAGDocument)
            .where(RAGDocument.id == placed.c.id)
            .values(
                # Cast, because a column of nothing but nulls has no type of its own.
                document_group_id=cast(placed.c.group_id, PG_UUID(as_uuid=True)),
                edition_label=cast(placed.c.label, String),
                edition_position=cast(placed.c.position, Integer),
                edition_decided_by=cast(placed.c.decided_by, String),
                edition_is_duplicate=placed.c.is_duplicate,
            )
            .execution_options(synchronize_session=False)
        )


async def inherit_place(db: AsyncSession, document_id: UUID, *, replaced_vector_id: str) -> bool:
    """Give a file the place of the earlier copy it replaces, unless it has one of its own.

    An earlier copy is a file of the same base at the same address, or - since an
    upload has no address - one of the same name when either of the two is an
    upload. A file the store matched by its bytes alone, under another name, is
    another file and hands nothing on.

    Returns:
        Whether it took a place from a file of another name: renamed at its source.
    """
    new = RAGDocument.__table__.alias("new_file")
    earlier = (
        select(
            RAGDocument.document_group_id,
            RAGDocument.edition_label,
            RAGDocument.edition_position,
            RAGDocument.edition_decided_by,
            RAGDocument.edition_is_duplicate,
            RAGDocument.filename,
        )
        .join(
            new,
            (new.c.id == document_id)
            & (new.c.id != RAGDocument.id)
            & (new.c.knowledge_base_id == RAGDocument.knowledge_base_id)
            & (new.c.collection_name == RAGDocument.collection_name)
            & or_(
                new.c.source_path == RAGDocument.source_path,
                (new.c.filename == RAGDocument.filename)
                & or_(new.c.source_path.is_(None), RAGDocument.source_path.is_(None)),
            ),
        )
        .where(
            RAGDocument.vector_document_id == replaced_vector_id,
            RAGDocument.edition_decided_by.is_not(None),
        )
        .order_by(RAGDocument.created_at.desc(), RAGDocument.id)
        .limit(1)
        .subquery("earlier")
    )
    renamed = await db.scalar(
        sql_update(RAGDocument)
        .where(RAGDocument.id == document_id, RAGDocument.edition_decided_by.is_(None))
        .values(
            document_group_id=earlier.c.document_group_id,
            edition_label=earlier.c.edition_label,
            edition_position=earlier.c.edition_position,
            edition_decided_by=earlier.c.edition_decided_by,
            edition_is_duplicate=earlier.c.edition_is_duplicate,
        )
        .returning(RAGDocument.filename != earlier.c.filename)
        .execution_options(synchronize_session=False)
    )
    return bool(renamed)


__all__ = [
    "EditionFile",
    "Place",
    "create",
    "delete",
    "files_of",
    "inherit_place",
    "known_documents",
    "lock_files",
    "names_of",
    "place",
    "places_of",
    "rename",
    "searchable_editions",
]
