"""The pictures kept for documents' indexed descriptions; flushes, never commits."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import ColumnElement, delete, not_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.rag_document import RAGDocument
from app.db.models.rag_document_picture import RAGDocumentPicture


async def get(db: AsyncSession, picture_id: UUID) -> RAGDocumentPicture | None:
    """One kept picture, by the id its description tag carries."""
    return await db.get(RAGDocumentPicture, picture_id)


async def keep(
    db: AsyncSession,
    *,
    rag_document_id: UUID,
    image_sha256: str,
    mime_type: str,
    page_num: int,
    storage_path: str,
) -> UUID:
    """Record a stored picture once and return its id; one kept already keeps its row.

    Raises:
        IntegrityError: The document no longer exists.
    """
    statement = insert(RAGDocumentPicture).values(
        rag_document_id=rag_document_id,
        image_sha256=image_sha256,
        mime_type=mime_type,
        page_num=page_num,
        storage_path=storage_path,
    )
    # An update rather than nothing on a conflict, so the kept row's id comes back.
    result = await db.execute(
        statement.on_conflict_do_update(
            constraint="uq_rag_document_pictures_sha",
            set_={"storage_path": statement.excluded.storage_path},
        ).returning(RAGDocumentPicture.id)
    )
    await db.flush()
    return result.scalar_one()


async def retain(db: AsyncSession, *, rag_document_id: UUID, digests: Collection[str]) -> list[str]:
    """Drop the pictures this document no longer holds, returning their storage paths."""
    result = await db.execute(
        delete(RAGDocumentPicture)
        .where(
            RAGDocumentPicture.rag_document_id == rag_document_id,
            not_(RAGDocumentPicture.image_sha256.in_(digests)),
        )
        .returning(RAGDocumentPicture.storage_path)
    )
    await db.flush()
    return list(result.scalars())


async def storage_paths(db: AsyncSession, document_ids: Collection[UUID]) -> list[str]:
    """The stored pictures of these documents, read before their rows are deleted."""
    if not document_ids:
        return []
    return await storage_paths_where(db, RAGDocument.id.in_(document_ids))


async def storage_paths_where(db: AsyncSession, where: ColumnElement[bool]) -> list[str]:
    """The stored pictures of the documents `where` selects, read before those rows are deleted."""
    rows = await db.scalars(
        select(RAGDocumentPicture.storage_path)
        .join(RAGDocument, RAGDocument.id == RAGDocumentPicture.rag_document_id)
        .where(where)
    )
    return list(rows)
