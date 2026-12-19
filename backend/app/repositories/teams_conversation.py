"""Teams conversations a bot has been in, and the service each lives on (#1985)."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent_exposure import AgentExposure
from app.db.models.channel_bot import ChannelBot
from app.db.models.teams_conversation import TeamsConversation


async def record(
    db: AsyncSession,
    *,
    organization_id: UUID,
    bot_id: UUID,
    key: str,
    conversation_id: str,
    service_url: str,
    tenant_id: str | None,
    conversation_type: str,
    name: str | None,
) -> None:
    """Remember where a conversation lives, as of the activity that just arrived.

    One upsert, because two activities from one conversation arrive together
    whenever somebody types quickly. A later activity overwrites the service -
    Teams moves a conversation between regions - and keeps a name it already
    had when this one carries none.
    """
    now = datetime.now(UTC)
    statement = insert(TeamsConversation).values(
        organization_id=organization_id,
        bot_id=bot_id,
        key=key,
        conversation_id=conversation_id,
        service_url=service_url,
        tenant_id=tenant_id,
        conversation_type=conversation_type,
        name=name,
        last_activity_at=now,
    )
    await db.execute(
        statement.on_conflict_do_update(
            constraint="uq_teams_conversation_bot_key",
            set_={
                "service_url": statement.excluded.service_url,
                "tenant_id": statement.excluded.tenant_id,
                "name": func.coalesce(statement.excluded.name, TeamsConversation.name),
                "last_activity_at": now,
                "updated_at": now,
            },
        )
    )


async def get_by_key(db: AsyncSession, key: str) -> TeamsConversation | None:
    """Any bot's record of a conversation - the conversation and its service are the same for all."""
    result = await db.execute(
        select(TeamsConversation)
        .where(TeamsConversation.key == key)
        .order_by(TeamsConversation.last_activity_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


SHARED_TYPES = ("channel", "groupChat")
"""The conversations more than one person is in - where a bot may look a new
member up to greet them. Not where a routine may post: see `get_postable`."""

GROUP_CHAT = "groupChat"


def _postable_by(user_id: UUID | None) -> ColumnElement[bool]:
    """A team channel, which the team can read, or a group chat (#3854).

    With nobody behind the request, a channel only. Whether the person is in a
    group chat is Teams' to say: `teams_post.in_group_chat` asks it. A personal
    chat is somebody's own and is never postable.
    """
    if user_id is None:
        return TeamsConversation.conversation_type == "channel"
    return TeamsConversation.conversation_type.in_(("channel", GROUP_CHAT))


def _agents_bot(agent_id: UUID) -> ColumnElement[bool]:
    """Whether the conversation's bot is the agent's: an active exposure binds them."""
    return exists().where(
        AgentExposure.channel_bot_id == TeamsConversation.bot_id,
        AgentExposure.agent_id == agent_id,
        AgentExposure.is_active.is_(True),
    )


async def get_postable(
    db: AsyncSession,
    conversation_id: UUID,
    *,
    organization_id: UUID,
    agent_id: UUID,
    poster_user_id: UUID | None,
) -> TeamsConversation | None:
    """Where the agent's routine may post for this person, or None.

    A channel, or a group chat when somebody is behind the request, of this
    organization's bot for `agent_id`. A group chat still needs Teams to say
    the person is in it.
    """
    result = await db.execute(
        select(TeamsConversation).where(
            TeamsConversation.id == conversation_id,
            TeamsConversation.organization_id == organization_id,
            _postable_by(poster_user_id),
            _agents_bot(agent_id),
        )
    )
    return result.scalar_one_or_none()


async def list_postable(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID | None, agent_id: UUID | None
) -> list[TeamsConversation]:
    """Where this person may have a routine post, latest first; only `agent_id`'s bot's when given.

    Group chats are candidates: Teams says which of them the person is in.
    """
    statement = (
        select(TeamsConversation)
        .join(ChannelBot, ChannelBot.id == TeamsConversation.bot_id)
        .where(
            TeamsConversation.organization_id == organization_id,
            ChannelBot.is_active.is_(True),
            _postable_by(user_id),
        )
        .order_by(TeamsConversation.last_activity_at.desc())
    )
    if agent_id is not None:
        statement = statement.where(_agents_bot(agent_id))
    result = await db.execute(statement)
    return list(result.scalars().all())


async def get_by_id(db: AsyncSession, conversation_id: UUID) -> TeamsConversation | None:
    return await db.get(TeamsConversation, conversation_id)


async def list_shared(
    db: AsyncSession, *, organization_id: UUID, types: tuple[str, ...] = SHARED_TYPES
) -> list[TeamsConversation]:
    """The conversations of `types` an active bot of the organization is in, latest first."""
    result = await db.execute(
        select(TeamsConversation)
        .join(ChannelBot, ChannelBot.id == TeamsConversation.bot_id)
        .where(
            TeamsConversation.organization_id == organization_id,
            TeamsConversation.conversation_type.in_(types),
            ChannelBot.is_active.is_(True),
        )
        .order_by(TeamsConversation.last_activity_at.desc())
    )
    return list(result.scalars().all())
