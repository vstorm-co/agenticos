"""The voice calls held in rooms (#3902)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.conversation import Conversation
from app.db.models.room_activity import RoomCall


async def live(db: AsyncSession, room_id: UUID) -> RoomCall | None:
    """The call nobody has ended, whether or not anybody is still in it."""
    return await db.scalar(
        select(RoomCall)
        .where(RoomCall.conversation_id == room_id, RoomCall.ended_at.is_(None))
        .execution_options(populate_existing=True)
    )


async def unfinished(db: AsyncSession) -> list[tuple[UUID, UUID, UUID]]:
    """Each call nobody has ended: its id, its room and the room's organization."""
    rows = await db.execute(
        select(RoomCall.id, RoomCall.conversation_id, Conversation.organization_id)
        .join(Conversation, Conversation.id == RoomCall.conversation_id)
        .where(RoomCall.ended_at.is_(None))
        # In one order, so that two sweeps never wait for each other.
        .order_by(RoomCall.conversation_id)
    )
    return [(call_id, room_id, org) for call_id, room_id, org in rows]


async def start(db: AsyncSession, room_id: UUID) -> RoomCall:
    call = RoomCall(conversation_id=room_id)
    db.add(call)
    await db.flush()
    await db.refresh(call)
    return call


async def take_part(db: AsyncSession, call: RoomCall, user_id: UUID) -> None:
    if user_id not in call.participant_ids:
        call.participant_ids = [*call.participant_ids, user_id]
        await db.flush()


async def note(db: AsyncSession, call: RoomCall, notes: str, *, by: UUID) -> None:
    call.notes = notes
    call.notes_by = by
    await db.flush()


async def announced(db: AsyncSession, call: RoomCall, message_id: UUID) -> None:
    """Keep which message of the room tells of this call."""
    call.message_id = message_id
    await db.flush()


async def end(db: AsyncSession, call: RoomCall, at: datetime, *, minutes: int | None) -> None:
    call.ended_at = at
    call.minutes = minutes
    await db.flush()
