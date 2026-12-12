"""Message reaction repository."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.message_reaction import MessageReaction
from app.db.models.user import User


@dataclass(frozen=True, slots=True)
class ReactionRow:
    """One reaction with the name of whoever put it there."""

    message_id: UUID
    user_id: UUID
    emoji: str
    name: str
    created_at: datetime


async def add(db: AsyncSession, *, message_id: UUID, user_id: UUID, emoji: str) -> None:
    """Put an emoji on a message; putting the same one there again changes nothing."""
    await db.execute(
        pg_insert(MessageReaction)
        .values(message_id=message_id, user_id=user_id, emoji=emoji)
        .on_conflict_do_nothing(constraint="uq_message_reaction")
    )


async def remove(db: AsyncSession, *, message_id: UUID, user_id: UUID, emoji: str) -> None:
    """Take a person's emoji off a message, if it was there."""
    await db.execute(
        delete(MessageReaction).where(
            MessageReaction.message_id == message_id,
            MessageReaction.user_id == user_id,
            MessageReaction.emoji == emoji,
        )
    )


async def rows_for(db: AsyncSession, message_ids: Sequence[UUID]) -> list[ReactionRow]:
    """Every reaction on these messages, oldest first, with each reactor's name."""
    if not message_ids:
        return []
    result = await db.execute(
        select(
            MessageReaction.message_id,
            MessageReaction.user_id,
            MessageReaction.emoji,
            User.full_name,
            User.email,
            MessageReaction.created_at,
        )
        .join(User, User.id == MessageReaction.user_id)
        .where(MessageReaction.message_id.in_(message_ids))
        .order_by(MessageReaction.created_at, MessageReaction.id)
    )
    return [
        ReactionRow(
            message_id=row.message_id,
            user_id=row.user_id,
            emoji=row.emoji,
            name=row.full_name or row.email,
            created_at=row.created_at,
        )
        for row in result.all()
    ]


async def of_user(db: AsyncSession, user_id: UUID) -> list[MessageReaction]:
    """Everything one person reacted with, newest first - for their data export."""
    result = await db.execute(
        select(MessageReaction)
        .where(MessageReaction.user_id == user_id)
        .order_by(MessageReaction.created_at.desc())
    )
    return list(result.scalars().all())
