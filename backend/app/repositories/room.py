"""Rooms as conversations: creating, finding and listing them (#3902)."""

from collections.abc import Collection
from typing import Any
from uuid import UUID

from sqlalchemy import String, case, cast, delete, func, or_, select
from sqlalchemy import update as sql_update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.locks import LockScope, hold_subject
from app.db.models.agent_run import AgentRun
from app.db.models.conversation import Conversation, Message, RoomMessageHide
from app.db.models.conversation_last_read import ConversationLastRead
from app.db.models.room_activity import RoomCall
from app.db.models.user import User
from app.db.models.visual import Visual
from app.repositories.conversation import room_line
from app.repositories.conversation_member import is_member


async def hide_for(db: AsyncSession, message_ids: list[UUID], user_id: UUID) -> None:
    await db.execute(
        pg_insert(RoomMessageHide)
        .values([{"message_id": mid, "user_id": user_id} for mid in message_ids])
        .on_conflict_do_nothing()
    )


async def hidden_ids(db: AsyncSession, message_ids: Collection[UUID], user_id: UUID) -> set[UUID]:
    """Include withdrawals and permanent deletions after a shared live frame was recorded."""
    wanted = set(message_ids)
    if not wanted:
        return set()
    personal = select(RoomMessageHide.message_id).where(
        RoomMessageHide.user_id == user_id, RoomMessageHide.message_id.in_(wanted)
    )
    withdrawn = select(Message.id).where(Message.id.in_(wanted), Message.room_removed)
    hidden = set(await db.scalars(personal.union_all(withdrawn)))
    present = set(await db.scalars(select(Message.id).where(Message.id.in_(wanted))))
    # A moderator's permanent delete removes the row. The live trace still names
    # that id, so a missing row is treated as hidden rather than as still visible.
    return hidden | (wanted - present)


async def creation_counts(
    db: AsyncSession, *, organization_id: UUID, creator_id: UUID
) -> tuple[int, int]:
    """Serialize admission through commit. Count all retained rooms, including archives."""
    await hold_subject(db, LockScope.ROOM_CREATION_PER_ORG, organization_id)
    row = (
        await db.execute(
            select(
                func.count(), func.count().filter(Conversation.room_creator_id == creator_id)
            ).where(
                Conversation.organization_id == organization_id,
                Conversation.kind == "room",
                # Two people writing to each other opened no room of their own.
                Conversation.direct_key.is_(None),
            )
        )
    ).one()
    return row[0], row[1]


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    creator_id: UUID,
    name: str,
    description: str | None,
    visibility: str,
) -> Conversation:
    """A new room, with nobody in it yet."""
    room = Conversation(
        organization_id=organization_id,
        kind="room",
        room_creator_id=creator_id,
        title=name,
        description=description,
        visibility=visibility,
    )
    db.add(room)
    await db.flush()
    await db.refresh(room)
    return room


async def global_room(db: AsyncSession, organization_id: UUID) -> Conversation | None:
    """The room everybody in the organization is in, or `None` before it has one."""
    return await db.scalar(
        select(Conversation).where(
            Conversation.organization_id == organization_id, Conversation.is_global
        )
    )


async def create_global(db: AsyncSession, organization_id: UUID) -> Conversation:
    """The organization's own room, under the first free name.

    Opening rooms is serialized by the organization's lock, so no other room takes
    the name, and no second one is made, before this commits.
    """
    name, number = "Global", 1
    while await name_taken(db, organization_id=organization_id, name=name):
        number += 1
        name = f"Global {number}"
    room = Conversation(
        organization_id=organization_id,
        kind="room",
        title=name,
        visibility="open",
        is_global=True,
    )
    db.add(room)
    await db.flush()
    await db.refresh(room)
    return room


async def empty(db: AsyncSession, room_id: UUID) -> None:
    """Take out all that was said in a room, and leave the room and its people."""
    await db.execute(delete(Message).where(Message.conversation_id == room_id))
    await db.execute(delete(Visual).where(Visual.conversation_id == room_id))
    await db.execute(delete(RoomCall).where(RoomCall.conversation_id == room_id))
    await db.execute(
        sql_update(Conversation)
        .where(Conversation.id == room_id)
        .values(
            summary_messages=None,
            summary_ordinal=None,
            room_post_bytes=0,
            updated_at=func.clock_timestamp(),
        )
    )


async def direct(db: AsyncSession, *, organization_id: UUID, key: str) -> Conversation | None:
    """The conversation of the two people `key` names, held, or `None` before their first."""
    return await db.scalar(
        select(Conversation)
        .where(Conversation.organization_id == organization_id, Conversation.direct_key == key)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def create_direct(
    db: AsyncSession, *, organization_id: UUID, key: str, title: str
) -> Conversation:
    room = Conversation(
        organization_id=organization_id,
        kind="room",
        direct_key=key,
        title=title,
        visibility="private",
    )
    db.add(room)
    await db.flush()
    await db.refresh(room)
    return room


async def others_in_direct(
    db: AsyncSession, *, room_ids: Collection[UUID], user_id: UUID
) -> dict[UUID, User]:
    """Whom this person writes with in each of these conversations that is direct.

    Read from the key rather than the members, so a conversation keeps its name
    after the other person has left the organization.
    """
    if not room_ids:
        return {}
    mine = str(user_id)
    other = case(
        (
            func.split_part(Conversation.direct_key, ":", 1) == mine,
            func.split_part(Conversation.direct_key, ":", 2),
        ),
        else_=func.split_part(Conversation.direct_key, ":", 1),
    )
    rows = await db.execute(
        select(Conversation.id, User)
        .join(User, cast(User.id, String) == other)
        .where(Conversation.id.in_(list(room_ids)), Conversation.direct_key.is_not(None))
    )
    return dict(rows.all())


async def get(db: AsyncSession, *, organization_id: UUID, room_id: UUID) -> Conversation | None:
    """One of this organization's rooms; `None` for anything else, a chat included."""
    return await db.scalar(
        select(Conversation).where(
            Conversation.id == room_id,
            Conversation.organization_id == organization_id,
            Conversation.kind == "room",
        )
    )


async def lock(db: AsyncSession, room_id: UUID, *, organization_id: UUID) -> None:
    """Hold this room's row until the transaction ends, and read it again.

    Membership changes that decide who owns the room take this first, so they
    run one after another instead of each acting on roles the other is changing.
    The row is re-read under the lock, so a room already in the session shows
    what the change before this one committed - an archive included.
    """
    await db.execute(
        select(Conversation)
        # A room's row only: an id that names a chat holds nothing.
        .where(
            Conversation.id == room_id,
            Conversation.organization_id == organization_id,
            Conversation.kind == "room",
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def update(db: AsyncSession, room: Conversation, *, values: dict[str, Any]) -> Conversation:
    """Change a room's columns."""
    for field, value in values.items():
        setattr(room, field, value)
    await db.flush()
    await db.refresh(room)
    return room


async def case_messages(
    db: AsyncSession,
    *,
    room_id: UUID,
    run_id: UUID,
    root_id: UUID | None,
    history_limit: int,
    reply_limit: int,
) -> tuple[list[Message], list[Message]]:
    """Read the exact run and only the history on its line in an authorized room.

    Human posts can arrive between any two steps of the same agent turn.
    A thread includes its root but no adjacent main-line posts or sibling threads.
    A question asked in the main line heads the thread it is answered in, so what
    came before it is the main line.
    """
    question_id = (
        select(AgentRun.room_prompt_id)
        .where(AgentRun.id == run_id, AgentRun.conversation_id == room_id)
        .scalar_subquery()
    )
    line = Message.reply_to_message_id == root_id
    if root_id is not None:
        line = or_(line, Message.id == root_id)
    turns = list(
        await db.scalars(
            select(Message)
            .where(
                Message.conversation_id == room_id,
                line,
                or_(Message.run_id == run_id, Message.id == question_id),
            )
            .order_by(Message.ordinal)
            .limit(reply_limit + 1)
        )
    )
    if not turns or turns[0].role != "user":
        return [], []
    question = turns[0]
    history = await db.scalars(
        select(Message)
        .where(
            Message.conversation_id == room_id,
            Message.ordinal < question.ordinal,
            room_line() if question.id == root_id else line,
        )
        .order_by(Message.ordinal.desc())
        .limit(history_limit)
    )
    return [*reversed(list(history)), question], [
        turn for turn in turns[1:] if turn.role == "assistant"
    ]


async def reserve_post(db: AsyncSession, room: Conversation, *, size: int, limit: int) -> bool:
    """Charge a locked room atomically with the post, across all rooms in the org.

    The transaction holds the organization lock until commit. A rollback undoes
    the charge, and deletion removes it even when retention deletes the room.
    """
    await hold_subject(db, LockScope.ROOM_POST_STORAGE_PER_ORG, room.organization_id)
    used = await db.scalar(
        select(func.sum(Conversation.room_post_bytes)).where(
            Conversation.organization_id == room.organization_id, Conversation.room_post_bytes > 0
        )
    )
    if int(used or 0) + size > limit:
        return False
    room.room_post_bytes += size
    await db.flush()
    return True


async def post_by_client_id(
    db: AsyncSession, *, room_id: UUID, author_id: UUID, client_id: str
) -> Message | None:
    """Find a retry under the room lock, scoped to this writer's plain posts."""
    return await db.scalar(
        select(Message)
        .options(selectinload(Message.tool_calls), selectinload(Message.files))
        .where(
            Message.conversation_id == room_id,
            Message.author_user_id == author_id,
            Message.role == "user",
            Message.run_id.is_(None),
            Message.client_message_id == client_id,
        )
        .limit(1)
    )


async def name_taken(
    db: AsyncSession, *, organization_id: UUID, name: str, excluding: UUID | None = None
) -> bool:
    """Whether another open room has this name. A hidden room must never cause a conflict."""
    query = select(Conversation.id).where(
        Conversation.organization_id == organization_id,
        Conversation.kind == "room",
        Conversation.visibility == "open",
        func.lower(Conversation.title) == name.lower(),
    )
    if excluding is not None:
        query = query.where(Conversation.id != excluding)
    return await db.scalar(query.limit(1)) is not None


async def listing(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    include_archived: bool,
    joined: bool | None,
    skip: int,
    limit: int,
) -> tuple[list[Conversation], int]:
    """Count and page only rooms this member may see, in a stable order.

    Archived rooms are visible only to members who explicitly request them.
    """
    member = is_member(user_id)
    joinable = (Conversation.visibility == "open") & Conversation.is_archived.is_(False)
    query = select(Conversation).where(
        Conversation.organization_id == organization_id,
        Conversation.kind == "room",
    )
    if joined is None:
        query = query.where(or_(member, joinable))
    elif joined:
        query = query.where(member)
    else:
        query = query.where(~member, joinable)
    if not include_archived:
        query = query.where(Conversation.is_archived.is_(False))
    total = await db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True))
    page = query.order_by(func.lower(Conversation.title), Conversation.id).offset(skip).limit(limit)
    return list(await db.scalars(page)), total or 0


async def news(
    db: AsyncSession, *, user_id: UUID, room_ids: Collection[UUID]
) -> dict[UUID, tuple[int, bool]]:
    """Per room: how many messages this reader has not read, and whether one names them.

    Unread is anything written after their last read that they did not write
    themselves - a teammate's message as much as an agent's answer. One query
    for the page; a room with nothing new is absent. Asked only for the rooms
    the reader is in: anybody else reads none of it.
    """
    if not room_ids:
        return {}
    names_them = Message.parts.contains(
        [{"type": "mention", "mention_kind": "member", "mention_id": str(user_id)}]
    )
    rows = await db.execute(
        select(
            Message.conversation_id,
            func.count(),
            func.coalesce(func.bool_or(names_them), False),
        )
        .outerjoin(
            ConversationLastRead,
            (ConversationLastRead.conversation_id == Message.conversation_id)
            & (ConversationLastRead.user_id == user_id),
        )
        .where(
            Message.conversation_id.in_(list(room_ids)),
            Message.room_removed.is_(False),
            Message.role.in_(("user", "assistant")),
            Message.author_user_id.is_distinct_from(user_id),
            or_(
                ConversationLastRead.read_ordinal.is_(None),
                Message.ordinal > ConversationLastRead.read_ordinal,
            ),
        )
        .group_by(Message.conversation_id)
    )
    return {room_id: (count, bool(named)) for room_id, count, named in rows.all()}


async def newest_message(db: AsyncSession, room_id: UUID) -> UUID | None:
    """The last message written in a room, or None in anything else and before the first."""
    return await db.scalar(
        select(Message.id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Message.conversation_id == room_id,
            Conversation.kind == "room",
            Message.room_removed.is_(False),
        )
        .order_by(Message.ordinal.desc())
        .limit(1)
    )
