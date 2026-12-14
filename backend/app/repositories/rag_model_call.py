"""Tenant and collection scoping for the Activity feed and its detail view."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer, with_expression

from app.db.models.rag_document import RAGDocument
from app.db.models.rag_model_call import RagModelCall, RagOperation


async def insert(db: AsyncSession, calls: list[RagModelCall]) -> None:
    db.add_all(calls)
    await db.flush()


def _visible(organization_id: UUID, bases: list[UUID]) -> Select[RagModelCall]:
    # Resolve a document's actual base. A collection name can be shared by unrelated bases.
    return (
        select(RagModelCall)
        .outerjoin(RAGDocument, RAGDocument.id == RagModelCall.document_id)
        .options(with_expression(RagModelCall.document_name, RAGDocument.filename))
        .where(
            RagModelCall.organization_id == organization_id,
            or_(RagModelCall.document_id.is_(None), RAGDocument.knowledge_base_id.in_(bases)),
            or_(
                RagModelCall.knowledge_base_id.is_(None), RagModelCall.knowledge_base_id.in_(bases)
            ),
        )
    )


async def list_calls(
    db: AsyncSession,
    *,
    organization_id: UUID,
    bases: list[UUID],
    since: datetime | None,
    until: datetime | None,
    operation: RagOperation | None,
    skip: int,
    limit: int,
) -> tuple[list[RagModelCall], int]:
    query = _visible(organization_id, bases)
    if since is not None:
        query = query.where(RagModelCall.started_at >= since)
    if until is not None:
        query = query.where(RagModelCall.started_at <= until)
    if operation is not None:
        query = query.where(RagModelCall.operation == operation)
    total = await db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True))
    page = (
        query.order_by(RagModelCall.started_at.desc(), RagModelCall.id.desc())
        .offset(skip)
        .limit(limit)
    )
    return list(await db.scalars(page)), total or 0


async def get_call(
    db: AsyncSession, *, organization_id: UUID, bases: list[UUID], call_id: UUID
) -> RagModelCall | None:
    query = _visible(organization_id, bases).where(RagModelCall.id == call_id)
    return await db.scalar(query.options(undefer(RagModelCall.payload)))


async def delete_expired(
    db: AsyncSession, *, organization_id: UUID, cutoff: datetime, limit: int
) -> int:
    batch = (
        select(RagModelCall.id)
        .where(RagModelCall.organization_id == organization_id, RagModelCall.started_at < cutoff)
        .limit(limit)
    )
    deleted = await db.scalars(
        delete(RagModelCall).where(RagModelCall.id.in_(batch)).returning(RagModelCall.id)
    )
    return len(deleted.all())
