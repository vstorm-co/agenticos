"""Rooms as conversations: creating, finding and listing them (#3902)."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.conversation import Conversation
from app.repositories.conversation_member import is_member


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    name: str,
    description: str | None,
    visibility: str,
) -> Conversation:
    """A new room, with nobody in it yet."""
    room = Conversation(
        organization_id=organization_id,
        kind="room",
        title=name,
        description=description,
        visibility=visibility,
    )
    db.add(room)
    await db.flush()
    await db.refresh(room)
    return room


async def get(db: AsyncSession, *, organization_id: UUID, room_id: UUID) -> Conversation | None:
    """One of this organization's rooms; `None` for anything else, a chat included."""
    return await db.scalar(
        select(Conversation).where(
            Conversation.id == room_id,
            Conversation.organization_id == organization_id,
            Conversation.kind == "room",
        )
    )


async def update(db: AsyncSession, room: Conversation, *, values: dict[str, Any]) -> Conversation:
    """Change a room's columns."""
    for field, value in values.items():
        setattr(room, field, value)
    await db.flush()
    await db.refresh(room)
    return room


async def name_taken(
    db: AsyncSession, *, organization_id: UUID, name: str, excluding: UUID | None = None
) -> bool:
    """Whether another room in this organization already has this name, in any case."""
    query = select(Conversation.id).where(
        Conversation.organization_id == organization_id,
        Conversation.kind == "room",
        func.lower(Conversation.title) == name.lower(),
    )
    if excluding is not None:
        query = query.where(Conversation.id != excluding)
    return await db.scalar(query.limit(1)) is not None


async def listing(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID, include_archived: bool
) -> list[Conversation]:
    """The rooms this person is in, and the open ones they may join, by name.

    An archived room is listed only to its members and only when asked for:
    nobody joins a room that is closed.
    """
    joinable = (Conversation.visibility == "open") & Conversation.is_archived.is_(False)
    query = select(Conversation).where(
        Conversation.organization_id == organization_id,
        Conversation.kind == "room",
        or_(is_member(user_id), joinable),
    )
    if not include_archived:
        query = query.where(Conversation.is_archived.is_(False))
    query = query.order_by(func.lower(Conversation.title), Conversation.id)
    return list(await db.scalars(query))
