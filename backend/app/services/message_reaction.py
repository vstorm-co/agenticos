"""Emoji reactions on chat messages: who may react, and what a reader sees."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_after_commit
from app.core.exceptions import NotFoundError, ValidationError
from app.core.permissions import AuthContext
from app.repositories import conversation as conversation_repo
from app.repositories import message_reaction as reaction_repo
from app.repositories import room_repo
from app.schemas.message_reaction import REACTION_EMOJI, ReactionGroup
from app.services import chat_room, rate_limit
from app.services.conversation import ConversationService
from app.services.reaction_groups import reactions_by_message

_REACTABLE_ROLES = frozenset({"user", "assistant"})


class MessageReactionService:
    """Put an emoji on a message somebody can read, or take theirs off."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _reactable(
        self,
        conversation_id: UUID,
        message_id: UUID,
        user_id: UUID,
        organization_id: UUID,
        ctx: AuthContext,
    ) -> bool:
        """Refuse a message the reader cannot see, or one that is nobody's words.

        The same read the transcript makes, so whoever can read a message can
        react to it - a teammate in a project chat, somebody it was shared with, a
        reader of a routine's run log, which only the reader's context admits.
        """
        conversation = await ConversationService(self.db).get_conversation(
            conversation_id,
            organization_id=organization_id,
            user_id=user_id,
            include_favourite=False,
            ctx=ctx,
        )
        in_room = getattr(conversation, "kind", "chat") == "room"
        if in_room:
            await rate_limit.require_write_budget(
                surface="room_reaction",
                organization_id=organization_id,
                user_id=user_id,
                member_limit=rate_limit.Limit(attempts=90),
                organization_limit=rate_limit.Limit(attempts=1800),
            )
            await room_repo.lock(self.db, conversation_id, organization_id=organization_id)
        message = await conversation_repo.get_message_by_id(self.db, message_id)
        if (
            message is None
            or message.conversation_id != conversation_id
            or (in_room and message.room_removed)
        ):
            raise NotFoundError(
                message="Message not found in this conversation",
                details={"message_id": str(message_id), "conversation_id": str(conversation_id)},
            )
        if message.role not in _REACTABLE_ROLES:
            raise ValidationError(
                message="Only a person's or an agent's message can be reacted to",
                details={"message_role": message.role},
            )

        return in_room

    def _notify(self, conversation_id: UUID, message_id: UUID) -> None:
        spawn_after_commit(
            self.db, chat_room.reactions(str(conversation_id), message_id), name="room-reactions"
        )

    @staticmethod
    def _known(emoji: str) -> str:
        if emoji not in REACTION_EMOJI:
            raise ValidationError(
                message="Not a reaction this chat offers",
                details={"emoji": emoji, "allowed": list(REACTION_EMOJI)},
            )
        return emoji

    async def react(
        self,
        *,
        conversation_id: UUID,
        message_id: UUID,
        user_id: UUID,
        organization_id: UUID,
        emoji: str,
        ctx: AuthContext,
    ) -> list[ReactionGroup]:
        """Add the reader's emoji (again is a no-op) and return the message's reactions."""
        self._known(emoji)
        in_room = await self._reactable(conversation_id, message_id, user_id, organization_id, ctx)
        await reaction_repo.add(self.db, message_id=message_id, user_id=user_id, emoji=emoji)
        if in_room:
            self._notify(conversation_id, message_id)
        return await self._groups(message_id, user_id)

    async def unreact(
        self,
        *,
        conversation_id: UUID,
        message_id: UUID,
        user_id: UUID,
        organization_id: UUID,
        emoji: str,
        ctx: AuthContext,
    ) -> list[ReactionGroup]:
        """Take the reader's emoji off (absent is a no-op) and return what is left."""
        self._known(emoji)
        in_room = await self._reactable(conversation_id, message_id, user_id, organization_id, ctx)
        await reaction_repo.remove(self.db, message_id=message_id, user_id=user_id, emoji=emoji)
        if in_room:
            self._notify(conversation_id, message_id)
        return await self._groups(message_id, user_id)

    async def _groups(self, message_id: UUID, reader_id: UUID) -> list[ReactionGroup]:
        return (await reactions_by_message(self.db, [message_id], reader_id)).get(message_id, [])
