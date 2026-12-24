"""What an agent reads of the room it works in: its messages, threads and files."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.models.agent import Agent
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Message
from app.db.models.user import User
from app.repositories.conversation import room_line


@dataclass(frozen=True)
class RoomFile:
    id: UUID
    filename: str
    mime_type: str
    size: int


@dataclass(frozen=True)
class RoomLine:
    """One message, with who wrote it and what hangs on it."""

    id: UUID
    ordinal: int
    thread_id: UUID
    """The message heading its thread: its own id outside one."""
    role: str
    speaker: str | None
    content: str
    at: datetime
    replies: int
    files: tuple[RoomFile, ...]


def _readable(room_id: UUID) -> ColumnElement[bool]:
    """What was said and is still there. That somebody joined is for the people."""
    return and_(
        Message.conversation_id == room_id,
        Message.role != "system",
        Message.guardrail_refused.is_(False),
        Message.room_removed.is_(False),
    )


async def lines(
    db: AsyncSession,
    room_id: UUID,
    *,
    limit: int,
    thread_id: UUID | None = None,
    message_id: UUID | None = None,
    search: str | None = None,
    before: int | None = None,
) -> list[RoomLine]:
    """The newest `limit` messages before `before`, oldest first.

    The room's own line, one thread, one message, or - searching - every message
    of the room whose text or file name holds the words.
    """
    reply = aliased(Message)
    replies = (
        select(func.count())
        .select_from(reply)
        .where(reply.reply_to_message_id == Message.id, reply.room_removed.is_(False))
        .correlate(Message)
        .scalar_subquery()
    )
    query = (
        select(Message, User.full_name, User.email, Agent.name, replies)
        .outerjoin(User, User.id == Message.author_user_id)
        .outerjoin(Agent, Agent.id == Message.agent_id)
        .where(_readable(room_id))
    )
    if message_id is not None:
        query = query.where(Message.id == message_id)
    elif search is not None:
        named = select(ChatFile.id).where(
            ChatFile.message_id == Message.id, ChatFile.filename.icontains(search, autoescape=True)
        )
        query = query.where(or_(Message.content.icontains(search, autoescape=True), named.exists()))
    elif thread_id is not None:
        query = query.where(or_(Message.id == thread_id, Message.reply_to_message_id == thread_id))
    else:
        query = query.where(room_line())
    if before is not None:
        query = query.where(Message.ordinal < before)
    rows = (await db.execute(query.order_by(Message.ordinal.desc()).limit(limit))).all()
    files: dict[UUID, list[RoomFile]] = {}
    for file in await db.execute(
        select(
            ChatFile.message_id,
            ChatFile.id,
            ChatFile.filename,
            ChatFile.mime_type,
            ChatFile.size,
        )
        .where(ChatFile.message_id.in_([row[0].id for row in rows]))
        .order_by(ChatFile.created_at, ChatFile.id)
    ):
        files.setdefault(file.message_id, []).append(
            RoomFile(file.id, file.filename, file.mime_type, file.size)
        )
    return [
        RoomLine(
            id=message.id,
            ordinal=message.ordinal,
            thread_id=message.reply_to_message_id or message.id,
            role=message.role,
            speaker=agent_name if message.role == "assistant" else full_name or email,
            content=message.content,
            at=message.created_at,
            replies=count,
            files=tuple(files.get(message.id, ())),
        )
        for message, full_name, email, agent_name, count in reversed(rows)
    ]


async def file(db: AsyncSession, room_id: UUID, file_id: UUID) -> ChatFile | None:
    """A file on a message of this room that is still there."""
    return await db.scalar(
        select(ChatFile)
        .join(Message, Message.id == ChatFile.message_id)
        .where(ChatFile.id == file_id, _readable(room_id))
    )
