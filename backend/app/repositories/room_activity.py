"""What a room keeps beside its messages: marks, polls, search and what is new (#3902)."""

from collections.abc import Collection, Sequence
from datetime import datetime
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import ColumnElement, delete, func, or_, select, true
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Message, RoomMessageHide
from app.db.models.conversation_last_read import ConversationLastRead
from app.db.models.conversation_member import ConversationMember
from app.db.models.room_activity import RoomCall, RoomMark, RoomPoll, RoomPollVote
from app.db.models.task_board import TaskBoard, TaskLink
from app.db.models.user import User
from app.db.models.virtual_table import VirtualTableRecord
from app.repositories._search import contains_ci

LISTED = 200
"""The most marks, polls or tasks one read of a room lists, newest first."""


def shown_in_room(reader_id: UUID) -> ColumnElement[bool]:
    """A room's messages this reader still sees: not withdrawn, not hidden by them."""
    hidden = (
        select(RoomMessageHide.message_id)
        .where(RoomMessageHide.message_id == Message.id, RoomMessageHide.user_id == reader_id)
        .correlate(Message)
        .exists()
    )
    return (
        Message.room_removed.is_(False)
        & Message.guardrail_refused.is_(False)
        & Message.role.in_(("user", "assistant"))
        & ~hidden
    )


def _shown(room_id: UUID, reader_id: UUID) -> ColumnElement[bool]:
    return (Message.conversation_id == room_id) & shown_in_room(reader_id)


async def shown_message(
    db: AsyncSession, *, room_id: UUID, message_id: UUID, reader_id: UUID
) -> Message | None:
    return await db.scalar(
        select(Message).where(Message.id == message_id, _shown(room_id, reader_id))
    )


async def set_mark(
    db: AsyncSession, *, message: Message, kind: str, text: str, marked_by: UUID, again: bool = True
) -> None:
    """Mark a message, or say it again: a decision's words change, who made it and when do not.

    With `again` false, a mark somebody already set keeps its words.
    """
    stmt = pg_insert(RoomMark).values(
        message_id=message.id,
        kind=kind,
        conversation_id=message.conversation_id,
        text=text,
        marked_by=marked_by,
    )
    key = ["message_id", "kind"]
    await db.execute(
        stmt.on_conflict_do_update(index_elements=key, set_={"text": stmt.excluded.text})
        if again
        else stmt.on_conflict_do_nothing(index_elements=key)
    )


async def clear_mark(db: AsyncSession, *, room_id: UUID, message_id: UUID, kind: str) -> None:
    await db.execute(
        delete(RoomMark).where(
            RoomMark.conversation_id == room_id,
            RoomMark.message_id == message_id,
            RoomMark.kind == kind,
        )
    )


async def is_marked(db: AsyncSession, *, message_id: UUID, kind: str) -> bool:
    return await db.get(RoomMark, (message_id, kind)) is not None


async def mark_count(db: AsyncSession, *, room_id: UUID, kind: str) -> int:
    return (
        await db.scalar(
            select(func.count()).where(RoomMark.conversation_id == room_id, RoomMark.kind == kind)
        )
        or 0
    )


async def marks(
    db: AsyncSession,
    *,
    room_id: UUID,
    reader_id: UUID,
    kind: str,
    since: datetime | None = None,
) -> list[tuple[RoomMark, Message]]:
    rows = await db.execute(
        select(RoomMark, Message)
        .join(Message, Message.id == RoomMark.message_id)
        .where(
            RoomMark.conversation_id == room_id,
            RoomMark.kind == kind,
            _shown(room_id, reader_id),
            true() if since is None else RoomMark.created_at > since,
        )
        .order_by(RoomMark.created_at.desc(), RoomMark.message_id)
        .limit(LISTED)
    )
    return [(mark, message) for mark, message in rows.all()]


async def add_poll(
    db: AsyncSession,
    *,
    message: Message,
    question: str,
    options: list[str],
    multiple: bool,
    asked_by: UUID | None,
) -> None:
    db.add(
        RoomPoll(
            message_id=message.id,
            conversation_id=message.conversation_id,
            question=question,
            options=options,
            multiple=multiple,
            asked_by=asked_by,
        )
    )
    await db.flush()


async def lock_poll(
    db: AsyncSession, *, room_id: UUID, message_id: UUID, reader_id: UUID
) -> tuple[RoomPoll, Message] | None:
    """One poll the reader sees, held so a vote and its closing happen one after another."""
    row = (
        await db.execute(
            select(RoomPoll, Message)
            .join(Message, Message.id == RoomPoll.message_id)
            .where(RoomPoll.message_id == message_id, _shown(room_id, reader_id))
            .with_for_update(of=RoomPoll)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    return None if row is None else (row[0], row[1])


async def close_poll(db: AsyncSession, poll: RoomPoll) -> None:
    poll.closed_at = func.clock_timestamp()
    await db.flush()
    await db.refresh(poll)


async def set_votes(
    db: AsyncSession, *, message_id: UUID, user_id: UUID, choices: Collection[int]
) -> None:
    await db.execute(
        delete(RoomPollVote).where(
            RoomPollVote.message_id == message_id, RoomPollVote.user_id == user_id
        )
    )
    if choices:
        await db.execute(
            pg_insert(RoomPollVote).values(
                [
                    {"message_id": message_id, "user_id": user_id, "choice": choice}
                    for choice in choices
                ]
            )
        )


async def polls(
    db: AsyncSession, *, room_id: UUID, reader_id: UUID
) -> list[tuple[RoomPoll, Message]]:
    rows = await db.execute(
        select(RoomPoll, Message)
        .join(Message, Message.id == RoomPoll.message_id)
        .where(RoomPoll.conversation_id == room_id, _shown(room_id, reader_id))
        .order_by(RoomPoll.created_at.desc(), RoomPoll.message_id)
        .limit(LISTED)
    )
    return [(poll, message) for poll, message in rows.all()]


async def votes(db: AsyncSession, message_ids: Collection[UUID]) -> list[tuple[RoomPollVote, User]]:
    if not message_ids:
        return []
    rows = await db.execute(
        select(RoomPollVote, User)
        .join(User, User.id == RoomPollVote.user_id)
        .where(RoomPollVote.message_id.in_(message_ids))
        .order_by(func.lower(func.coalesce(User.full_name, User.email)), User.id)
    )
    return [(vote, user) for vote, user in rows.all()]


async def calls(db: AsyncSession, *, room_id: UUID, reader_id: UUID) -> list[RoomCall]:
    """The calls a message this reader sees tells of, the one going on included."""
    return list(
        await db.scalars(
            select(RoomCall)
            .join(Message, Message.id == RoomCall.message_id)
            .where(RoomCall.conversation_id == room_id, _shown(room_id, reader_id))
            .order_by(RoomCall.started_at.desc(), RoomCall.id)
            .limit(LISTED)
        )
    )


async def readers(db: AsyncSession, *, room_id: UUID, besides: UUID) -> list[tuple[User, datetime]]:
    """How far the room's other members have read it, whoever read last first.

    Somebody who left keeps a row of when they last read; the room no longer shows it.
    """
    rows = await db.execute(
        select(User, ConversationLastRead.read_at)
        .join(ConversationLastRead, ConversationLastRead.user_id == User.id)
        .join(
            ConversationMember,
            (ConversationMember.user_id == User.id)
            & (ConversationMember.conversation_id == ConversationLastRead.conversation_id),
        )
        .where(ConversationLastRead.conversation_id == room_id, User.id != besides)
        .order_by(ConversationLastRead.read_at.desc(), User.id)
        .limit(LISTED)
    )
    return [(user, read_at) for user, read_at in rows.all()]


async def tasks(
    db: AsyncSession, *, room_id: UUID, organization_id: UUID
) -> list[tuple[UUID, VirtualTableRecord, TaskBoard]]:
    """The tasks made from the room's messages, newest first, each with its message."""
    rows = await db.execute(
        select(TaskLink.room_message_id, VirtualTableRecord, TaskBoard)
        .join(VirtualTableRecord, VirtualTableRecord.id == TaskLink.record_id)
        .join(TaskBoard, TaskBoard.id == TaskLink.board_id)
        .where(
            TaskBoard.organization_id == organization_id,
            TaskBoard.scope_kind == "room",
            TaskBoard.scope_id == room_id,
            TaskLink.room_message_id.is_not(None),
        )
        .order_by(VirtualTableRecord.created_at.desc(), VirtualTableRecord.id)
        .limit(LISTED)
    )
    return [
        (message_id, record, board)
        for message_id, record, board in rows.all()
        if message_id is not None
    ]


class Found(NamedTuple):
    message: Message
    files: list[str]


async def _with_files(
    db: AsyncSession, messages: Sequence[Message], terms: Sequence[str]
) -> list[Found]:
    """Each message with the names of its files, those matching a term when there are any."""
    if not messages:
        return []
    named = or_(*(contains_ci(ChatFile.filename, term) for term in terms)) if terms else true()
    rows = await db.execute(
        select(ChatFile.message_id, ChatFile.filename)
        .where(ChatFile.message_id.in_([message.id for message in messages]), named)
        .order_by(ChatFile.created_at, ChatFile.id)
    )
    files: dict[UUID | None, list[str]] = {}
    for message_id, filename in rows.all():
        files.setdefault(message_id, []).append(filename)
    return [Found(message, files.get(message.id, [])) for message in messages]


async def search(
    db: AsyncSession,
    *,
    room_id: UUID,
    reader_id: UUID,
    terms: Sequence[str],
    skip: int,
    limit: int,
) -> list[Found]:
    """Messages holding every term, in their words or a file's name, newest first.

    Parts of words match, which a word index would not do: people look for the
    piece they remember, and an inflected language rarely repeats a word exactly.
    The scan is of one room's messages.
    """

    def holds(term: str) -> ColumnElement[bool]:
        attached = (
            select(ChatFile.id)
            .where(ChatFile.message_id == Message.id, contains_ci(ChatFile.filename, term))
            .correlate(Message)
            .exists()
        )
        return or_(contains_ci(Message.content, term), attached)

    rows = await db.scalars(
        select(Message)
        .where(_shown(room_id, reader_id), *(holds(term) for term in terms))
        .order_by(Message.ordinal.desc())
        .offset(skip)
        .limit(limit)
    )
    return await _with_files(db, list(rows), terms)


class SinceThen(NamedTuple):
    message_count: int
    author_ids: list[UUID]
    agent_ids: list[UUID]


def _news(room_id: UUID, reader_id: UUID, since: datetime) -> ColumnElement[bool]:
    return (
        _shown(room_id, reader_id)
        & (Message.created_at > since)
        & Message.author_user_id.is_distinct_from(reader_id)
    )


async def since_then(
    db: AsyncSession, *, room_id: UUID, reader_id: UUID, since: datetime
) -> SinceThen:
    """How much was written after `since` by others, and by whom."""
    rows = (
        await db.execute(
            select(Message.role, Message.author_user_id, Message.agent_id, func.count())
            .where(_news(room_id, reader_id, since))
            .group_by(Message.role, Message.author_user_id, Message.agent_id)
            .order_by(func.count().desc())
        )
    ).all()
    # An agent's answer also keeps who asked; it was written by the agent.
    return SinceThen(
        message_count=sum(row[3] for row in rows),
        author_ids=[row[1] for row in rows if row[0] == "user" and row[1] is not None],
        agent_ids=list(
            dict.fromkeys(row[2] for row in rows if row[0] == "assistant" and row[2] is not None)
        ),
    )


async def naming(
    db: AsyncSession, *, room_id: UUID, reader_id: UUID, since: datetime, limit: int
) -> list[Found]:
    named = Message.parts.contains(
        [{"type": "mention", "mention_kind": "member", "mention_id": str(reader_id)}]
    )
    rows = await db.scalars(
        select(Message)
        .where(_news(room_id, reader_id, since), named)
        .order_by(Message.ordinal)
        .limit(limit)
    )
    return await _with_files(db, list(rows), [])


async def with_files(
    db: AsyncSession, *, room_id: UUID, reader_id: UUID, since: datetime, limit: int
) -> list[Found]:
    attached = (
        select(ChatFile.id).where(ChatFile.message_id == Message.id).correlate(Message).exists()
    )
    rows = await db.scalars(
        select(Message)
        .where(_news(room_id, reader_id, since), attached)
        .order_by(Message.ordinal.desc())
        .limit(limit)
    )
    return await _with_files(db, list(rows), [])
