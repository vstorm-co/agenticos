"""Room messages waiting for their hour (#3902)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.room_activity import RoomScheduledPost


async def add(
    db: AsyncSession,
    *,
    organization_id: UUID,
    room_id: UUID,
    author_id: UUID,
    content: str,
    mentioned_ids: list[UUID],
    send_at: datetime,
) -> RoomScheduledPost:
    post = RoomScheduledPost(
        organization_id=organization_id,
        conversation_id=room_id,
        author_id=author_id,
        content=content,
        mentioned_ids=mentioned_ids,
        send_at=send_at,
    )
    db.add(post)
    await db.flush()
    await db.refresh(post)
    return post


async def waiting(
    db: AsyncSession, *, room_id: UUID, author_id: UUID, limit: int
) -> list[RoomScheduledPost]:
    rows = await db.scalars(
        select(RoomScheduledPost)
        .where(
            RoomScheduledPost.conversation_id == room_id, RoomScheduledPost.author_id == author_id
        )
        .order_by(RoomScheduledPost.send_at, RoomScheduledPost.id)
        .limit(limit)
    )
    return list(rows)


async def lock(db: AsyncSession, post_id: UUID) -> RoomScheduledPost | None:
    """The post, held: cancelling it and sending it happen one after another."""
    return await db.scalar(
        select(RoomScheduledPost)
        .where(RoomScheduledPost.id == post_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def refuse(db: AsyncSession, post: RoomScheduledPost, reason: str) -> None:
    post.refusal = reason[:300]
    await db.flush()


async def remove(db: AsyncSession, post: RoomScheduledPost) -> None:
    await db.delete(post)
    await db.flush()
