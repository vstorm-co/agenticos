"""Room membership: who is in a room, and the predicate that says so in SQL (#3902)."""

from collections.abc import Collection, Mapping
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.db.models.content_report import MemberBlock
from app.db.models.conversation import Conversation, Message, RoomMessageHide
from app.db.models.conversation_last_read import ConversationLastRead
from app.db.models.conversation_member import ConversationMember
from app.db.models.user import User
from app.repositories.organization import rooms_allowed


def sources_visible(
    column: InstrumentedAttribute[list[UUID | None] | None]
    | InstrumentedAttribute[list[UUID] | None],
    organization_id: UUID | InstrumentedAttribute[UUID],
    user_id: UUID | None,
) -> ColumnElement[bool]:
    """Filter before pagination or aggregation. A missing room never matches."""
    rooms = (
        select(func.array_agg(ConversationMember.conversation_id))
        .where(
            ConversationMember.organization_id == organization_id,
            ConversationMember.user_id == user_id,
        )
        .scalar_subquery()
    )
    return or_(
        column.is_(None),
        and_(rooms_allowed(organization_id), column.contained_by(rooms).is_(True)),
    )


async def missing_source_room(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID | None,
    room_ids: Collection[UUID | None],
) -> bool:
    """Check all prompt sources against live memberships, including uncited examples."""
    required = set(room_ids)
    memberships = await db.scalar(
        select(func.count())
        .select_from(ConversationMember)
        .where(
            ConversationMember.organization_id == organization_id,
            ConversationMember.user_id == user_id,
            ConversationMember.conversation_id.in_(required),
            rooms_allowed(organization_id),
        )
    )
    return memberships != len(required)


async def outside_quoted_rooms(db: AsyncSession, chat: Conversation, user_id: UUID) -> bool:
    """Whether a chat holds the text of a room this person is not in, or that is gone."""
    return bool(chat.source_room_ids) and await missing_source_room(
        db,
        organization_id=chat.organization_id,
        user_id=user_id,
        room_ids=chat.source_room_ids or (),
    )


async def get(
    db: AsyncSession, *, conversation_id: UUID, user_id: UUID
) -> ConversationMember | None:
    """This person's place in this room, or `None` when they are not in it."""
    return await db.get(ConversationMember, (conversation_id, user_id))


async def current(
    db: AsyncSession, *, conversation_id: UUID, user_id: UUID
) -> ConversationMember | None:
    """This person's place in this room as the database holds it now.

    Unlike `get`, never answered from the session's identity map: read after
    `room_repo.lock`, it sees what a departure that held the lock committed.
    """
    return await db.scalar(
        select(ConversationMember)
        .where(
            ConversationMember.conversation_id == conversation_id,
            ConversationMember.user_id == user_id,
        )
        .execution_options(populate_existing=True)
    )


def is_member(user_id: UUID) -> ColumnElement[bool]:
    """Whether `user_id` is in the `Conversation` of the enclosing query.

    Correlated to the outer `Conversation`, so the SQL readers - search, and
    anything that filters conversations in a query - ask the question
    `ConversationService._may_read` asks of one row.
    """
    return (
        select(ConversationMember.conversation_id)
        .where(
            ConversationMember.conversation_id == Conversation.id,
            ConversationMember.user_id == user_id,
        )
        .correlate(Conversation)
        .exists()
    )


async def add(
    db: AsyncSession,
    *,
    organization_id: UUID,
    conversation_id: UUID,
    roles: Mapping[UUID, str],
    muted: bool = False,
) -> set[UUID]:
    """Add these people and say who was not in it before. A repeated invite keeps the role."""
    result = await db.execute(
        pg_insert(ConversationMember)
        .values(
            [
                {
                    "organization_id": organization_id,
                    "conversation_id": conversation_id,
                    "user_id": user_id,
                    "role": role,
                    "muted": muted,
                }
                for user_id, role in roles.items()
            ]
        )
        .on_conflict_do_nothing(
            index_elements=[ConversationMember.conversation_id, ConversationMember.user_id]
        )
        .returning(ConversationMember.user_id)
    )
    return set(result.scalars())


async def room_recipients(
    db: AsyncSession, *, organization_id: UUID, room_id: UUID, recipients: Collection[UUID]
) -> set[UUID]:
    """Intersect the configured notification audience with live room membership."""
    return set(
        await db.scalars(
            select(ConversationMember.user_id).where(
                ConversationMember.organization_id == organization_id,
                ConversationMember.conversation_id == room_id,
                ConversationMember.user_id.in_(recipients),
                rooms_allowed(organization_id),
            )
        )
    )


async def in_organization(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> list[tuple[ConversationMember, Conversation]]:
    """This person's place in every room they are in within one organization.

    In room order, so two departures spanning the same rooms lock them in the
    same order and cannot deadlock.
    """
    result = await db.execute(
        select(ConversationMember, Conversation)
        .join(Conversation, Conversation.id == ConversationMember.conversation_id)
        .where(
            ConversationMember.organization_id == organization_id,
            ConversationMember.user_id == user_id,
        )
        .order_by(ConversationMember.conversation_id)
    )
    return [(member, room) for member, room in result.all()]


async def of_user(
    db: AsyncSession, *, user_id: UUID
) -> list[tuple[ConversationMember, Conversation]]:
    """This person's place in every room they are in, in every organization, in room order."""
    result = await db.execute(
        select(ConversationMember, Conversation)
        .join(Conversation, Conversation.id == ConversationMember.conversation_id)
        .where(ConversationMember.user_id == user_id)
        .order_by(ConversationMember.conversation_id)
    )
    return [(member, room) for member, room in result.all()]


async def set_role(
    db: AsyncSession, member: ConversationMember, *, role: str
) -> ConversationMember:
    """Change a member's role in their room."""
    member.role = role
    await db.flush()
    await db.refresh(member)
    return member


async def remove(db: AsyncSession, member: ConversationMember) -> None:
    """Take a person out of a room."""
    await db.delete(member)
    await db.flush()


async def list_with_people(
    db: AsyncSession, *, conversation_id: UUID
) -> list[tuple[ConversationMember, User]]:
    """A room's members with their accounts, owners first, then by who joined first."""
    result = await db.execute(
        select(ConversationMember, User)
        .join(User, User.id == ConversationMember.user_id)
        .where(ConversationMember.conversation_id == conversation_id)
        .order_by(
            (ConversationMember.role == "owner").desc(),
            ConversationMember.joined_at.asc(),
            ConversationMember.user_id.asc(),
        )
    )
    return [(member, user) for member, user in result.all()]


async def counts(db: AsyncSession, *, conversation_ids: Collection[UUID]) -> dict[UUID, int]:
    """How many people are in each of these rooms."""
    if not conversation_ids:
        return {}
    result = await db.execute(
        select(ConversationMember.conversation_id, func.count())
        .where(ConversationMember.conversation_id.in_(conversation_ids))
        .group_by(ConversationMember.conversation_id)
    )
    return dict(result.all())


async def roles_of(
    db: AsyncSession, *, user_id: UUID, conversation_ids: Collection[UUID]
) -> dict[UUID, str]:
    """This person's role in each of these rooms they are in."""
    if not conversation_ids:
        return {}
    result = await db.execute(
        select(ConversationMember.conversation_id, ConversationMember.role).where(
            ConversationMember.user_id == user_id,
            ConversationMember.conversation_id.in_(conversation_ids),
        )
    )
    return dict(result.all())


async def muted_in(
    db: AsyncSession, *, user_id: UUID, conversation_ids: Collection[UUID]
) -> set[UUID]:
    """Which of these rooms this person asked not to be notified about."""
    if not conversation_ids:
        return set()
    return set(
        await db.scalars(
            select(ConversationMember.conversation_id).where(
                ConversationMember.user_id == user_id,
                ConversationMember.conversation_id.in_(conversation_ids),
                ConversationMember.muted,
            )
        )
    )


async def set_muted(db: AsyncSession, member: ConversationMember, *, muted: bool) -> None:
    """Whether this person is notified about what is written in the room."""
    member.muted = muted
    await db.flush()


async def untold(db: AsyncSession, message: Message, *, only: UUID | None = None) -> list[UUID]:
    """Who in the room - or whether `only` this person - still has to hear of this message.

    Not its author, nobody who muted the room, blocked the author or hid the
    message, nobody who has read it since, and nobody it names: a mention has a
    notification of its own. A reply inside a thread is for those already in it.
    """
    member = ConversationMember.user_id
    blocked = select(MemberBlock.id).where(
        MemberBlock.organization_id == ConversationMember.organization_id,
        MemberBlock.blocker_user_id == member,
        MemberBlock.blocked_user_id == message.author_user_id,
    )
    hidden = select(RoomMessageHide.message_id).where(
        RoomMessageHide.message_id == message.id, RoomMessageHide.user_id == member
    )
    read = select(ConversationLastRead.user_id).where(
        ConversationLastRead.conversation_id == message.conversation_id,
        ConversationLastRead.user_id == member,
        ConversationLastRead.read_ordinal >= message.ordinal,
    )
    query = (
        select(member)
        .join(User, User.id == member)
        .where(
            ConversationMember.conversation_id == message.conversation_id,
            User.is_active,
            member != message.author_user_id,
            ~ConversationMember.muted,
            ~blocked.exists(),
            ~hidden.exists(),
            ~read.exists(),
            true() if only is None else member == only,
        )
    )
    if message.reply_to_message_id is not None:
        thread = select(Message.author_user_id).where(
            or_(
                Message.id == message.reply_to_message_id,
                Message.reply_to_message_id == message.reply_to_message_id,
            ),
            Message.author_user_id.is_not(None),
        )
        query = query.where(member.in_(thread))
    named = {
        str(part.get("mention_id"))
        for part in message.parts or []
        if part.get("type") == "mention" and part.get("mention_kind") == "member"
    }
    return [user_id for user_id in await db.scalars(query) if str(user_id) not in named]


async def longest_present(db: AsyncSession, *, conversation_id: UUID) -> ConversationMember | None:
    """The member who joined first, who inherits a room its owner leaves."""
    return await db.scalar(
        select(ConversationMember)
        .where(ConversationMember.conversation_id == conversation_id)
        .order_by(ConversationMember.joined_at.asc(), ConversationMember.user_id.asc())
        .limit(1)
    )
