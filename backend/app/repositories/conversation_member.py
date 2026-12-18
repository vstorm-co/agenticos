"""Room membership: who is in a room, and the predicate that says so in SQL (#3902)."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.conversation import Conversation
from app.db.models.conversation_member import ConversationMember
from app.db.models.user import User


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
    db: AsyncSession, *, organization_id: UUID, conversation_id: UUID, user_id: UUID, role: str
) -> None:
    """Put a person in a room; somebody already in it stays as they are.

    `ON CONFLICT DO NOTHING` rather than a check before the insert: two joins
    sent at once both pass any check, and the second would otherwise fail on
    the primary key with a server error instead of finding the person in.
    """
    await db.execute(
        pg_insert(ConversationMember)
        .values(
            organization_id=organization_id,
            conversation_id=conversation_id,
            user_id=user_id,
            role=role,
        )
        .on_conflict_do_nothing(
            index_elements=[ConversationMember.conversation_id, ConversationMember.user_id]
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


async def longest_present(db: AsyncSession, *, conversation_id: UUID) -> ConversationMember | None:
    """The member who joined first, who inherits a room its owner leaves."""
    return await db.scalar(
        select(ConversationMember)
        .where(ConversationMember.conversation_id == conversation_id)
        .order_by(ConversationMember.joined_at.asc(), ConversationMember.user_id.asc())
        .limit(1)
    )
