"""Comments on table records (#3900)."""

from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.record_comment import RecordComment


async def list_for_record(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    record_id: UUID,
    skip: int,
    limit: int,
) -> list[RecordComment]:
    """A record's comments, oldest first."""
    query = (
        select(RecordComment)
        .where(
            RecordComment.organization_id == organization_id,
            RecordComment.table_id == table_id,
            RecordComment.record_id == record_id,
        )
        .order_by(RecordComment.created_at, RecordComment.id)
        .offset(skip)
        .limit(limit)
    )
    return list((await db.scalars(query)).all())


async def list_thread(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    record_id: UUID,
    thread_id: UUID,
    limit: int,
) -> list[RecordComment]:
    """A thread's newest `limit` comments - its first among them - oldest first."""
    query = (
        select(RecordComment)
        .where(
            RecordComment.organization_id == organization_id,
            RecordComment.table_id == table_id,
            RecordComment.record_id == record_id,
            or_(RecordComment.id == thread_id, RecordComment.parent_id == thread_id),
        )
        .order_by(RecordComment.created_at.desc(), RecordComment.id.desc())
        .limit(limit)
    )
    return list(reversed((await db.scalars(query)).all()))


async def get(
    db: AsyncSession, comment_id: UUID, *, organization_id: UUID, table_id: UUID, record_id: UUID
) -> RecordComment | None:
    return await db.scalar(
        select(RecordComment).where(
            RecordComment.id == comment_id,
            RecordComment.organization_id == organization_id,
            RecordComment.table_id == table_id,
            RecordComment.record_id == record_id,
        )
    )


async def add(
    db: AsyncSession,
    *,
    organization_id: UUID,
    table_id: UUID,
    record_id: UUID,
    parent_id: UUID | None,
    author_user_id: UUID | None,
    source: dict[str, Any],
    body: str,
    mentions: list[dict[str, str]],
) -> RecordComment:
    comment = RecordComment(
        organization_id=organization_id,
        table_id=table_id,
        record_id=record_id,
        parent_id=parent_id,
        author_user_id=author_user_id,
        source=source,
        body=body,
        mentions=mentions,
    )
    db.add(comment)
    await db.flush()
    await db.refresh(comment)
    return comment


async def edit(
    db: AsyncSession, comment: RecordComment, *, body: str, mentions: list[dict[str, str]]
) -> RecordComment:
    comment.body = body
    comment.mentions = mentions
    await db.flush()
    await db.refresh(comment)
    return comment


async def delete(db: AsyncSession, comment: RecordComment) -> None:
    await db.delete(comment)
    await db.flush()
