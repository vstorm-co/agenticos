"""Picture descriptions kept per document; flushes, never commits."""

from collections.abc import Collection, Mapping
from uuid import UUID

from sqlalchemy import and_, delete, not_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.rag_image_description import RAGImageDescription


async def get_many(
    db: AsyncSession,
    *,
    rag_document_id: UUID,
    model: str,
    settings_hash: str,
    digests: Collection[str],
) -> dict[str, str]:
    """This document's kept descriptions of the pictures with these sha256 digests."""
    if not digests:
        return {}
    rows = await db.execute(
        select(RAGImageDescription.image_sha256, RAGImageDescription.description).where(
            RAGImageDescription.rag_document_id == rag_document_id,
            RAGImageDescription.model == model,
            RAGImageDescription.settings_hash == settings_hash,
            RAGImageDescription.image_sha256.in_(digests),
        )
    )
    return dict(rows.all())


async def put_many(
    db: AsyncSession,
    *,
    rag_document_id: UUID,
    model: str,
    settings_hash: str,
    found: Mapping[str, str],
) -> None:
    """Keep descriptions; a key already kept keeps its first answer.

    Raises:
        IntegrityError: The document no longer exists.
    """
    if not found:
        return
    await db.execute(
        insert(RAGImageDescription)
        .values(
            [
                {
                    "rag_document_id": rag_document_id,
                    "image_sha256": sha,
                    "model": model,
                    "settings_hash": settings_hash,
                    "description": description,
                }
                for sha, description in found.items()
            ]
        )
        .on_conflict_do_nothing(constraint="uq_rag_image_descriptions_key")
    )
    await db.flush()


async def retain(
    db: AsyncSession,
    *,
    rag_document_id: UUID,
    model: str,
    settings_hash: str,
    digests: Collection[str],
) -> None:
    """Drop what this document no longer holds, and what another model or prompt said."""
    await db.execute(
        delete(RAGImageDescription).where(
            RAGImageDescription.rag_document_id == rag_document_id,
            not_(
                and_(
                    RAGImageDescription.image_sha256.in_(digests),
                    RAGImageDescription.model == model,
                    RAGImageDescription.settings_hash == settings_hash,
                )
            ),
        )
    )
    await db.flush()
