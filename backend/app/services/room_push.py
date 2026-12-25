"""Telling the people of a room, on their phones and browsers, what was written in it.

Only a push: the room itself says what is new in the console, so the notification
inbox is not filled with every message. A mention is told by `NotificationService`
to whoever it names, muted or not, and is not told here a second time.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.conversation import Conversation, Message
from app.repositories import conversation_member as conversation_member_repo
from app.repositories import conversation_repo
from app.repositories import organization as organization_repo
from app.repositories import room as room_repo
from app.repositories import user as user_repo
from app.schemas.conversation import ChatPerson
from app.services.background_jobs import enqueue
from app.services.presence import PresenceService
from app.services.push import PushService
from app.services.web_push import PushMessage
from app.worker.jobs import TELL_ROOM, TellRoom

_EXCERPT = 200
_SEND_SECONDS = 20.0


class RoomPushService:
    def __init__(self, db: AsyncSession, *, push: PushService | None = None) -> None:
        self.db = db
        self.push = push or PushService(db)

    async def tell(self, organization_id: UUID, message_id: UUID) -> int:
        """Queue a push for each person who should hear of a message, and say how many."""
        found = await self._message(organization_id, message_id)
        if found is None:
            return 0
        _, message = found
        waiting = await conversation_member_repo.untold(self.db, message)
        told = await self.push.subscribed(waiting) if waiting else set()
        for user_id in told:
            await enqueue(
                self.db,
                TELL_ROOM,
                TellRoom(organization_id=organization_id, message_id=message_id, user_id=user_id),
                organization_id=organization_id,
            )
        return len(told)

    async def tell_one(self, organization_id: UUID, message_id: UUID, user_id: UUID) -> bool:
        """Push a message to one person, if as of now they should still hear of it."""
        found = await self._message(organization_id, message_id)
        if found is None:
            return False
        room, message = found
        if not await conversation_member_repo.untold(self.db, message, only=user_id):
            return False
        author = (
            None
            if message.author_user_id is None
            else await user_repo.get_by_id(self.db, message.author_user_id)
        )
        if author is None:
            return False
        # Read here: a file's name is what a message without words is called by.
        await self.db.refresh(message, ["files"])
        await self.push.send(
            user_id,
            _worded(
                room,
                message,
                author=ChatPerson.of(author).name,
                silent=await PresenceService(self.db).in_focus(organization_id, user_id),
            ),
            timeout=_SEND_SECONDS,
        )
        return True

    async def _message(
        self, organization_id: UUID, message_id: UUID
    ) -> tuple[Conversation, Message] | None:
        """A person's message still standing in a room still open, with its room."""
        if not await organization_repo.rooms_enabled(self.db, organization_id):
            return None
        message = await conversation_repo.get_message_by_id(self.db, message_id)
        if message is None or message.room_removed or message.author_user_id is None:
            return None
        room = await room_repo.get(
            self.db, organization_id=organization_id, room_id=message.conversation_id
        )
        return None if room is None or room.is_archived else (room, message)


def _worded(room: Conversation, message: Message, *, author: str, silent: bool) -> PushMessage:
    said = message.content.strip() or ", ".join(file.filename for file in message.files)
    said = said if len(said) <= _EXCERPT else said[: _EXCERPT - 1].rstrip() + "…"
    direct = room.direct_key is not None
    return PushMessage(
        title=author if direct else room.title or author,
        body=said if direct else f"{author}: {said}",
        url=f"/chat?id={room.id}&message={message.id}&org={room.organization_id}",
        # The room's newest message takes the place of the one before it.
        tag=f"room-{room.id}",
        silent=silent,
    )
