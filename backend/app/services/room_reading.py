"""A room, read by an agent working in it.

Whoever asked the agent has to be in the room at the time of each read, so an
answer still being written stops reading a room its asker was taken out of. Every
read opens its own session, as a tool must not use the one its run is on.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.chat_file import ChatFile
from app.db.session import get_db_context
from app.repositories import conversation_member as conversation_member_repo
from app.repositories import organization as organization_repo
from app.repositories import room as room_repo
from app.repositories import room_reading as reading_repo
from app.repositories.room_reading import RoomLine


@dataclass(frozen=True)
class RoomPage:
    """A window of a room, and where the messages before it start."""

    lines: list[RoomLine]
    earlier: int | None


@dataclass(frozen=True)
class RoomReading:
    """One room as one of its members may read it."""

    organization_id: UUID
    room_id: UUID
    reader_id: UUID

    @asynccontextmanager
    async def _open(self) -> AsyncGenerator[AsyncSession | None]:
        async with get_db_context() as db:
            if not await organization_repo.rooms_enabled(db, self.organization_id):
                yield None
                return
            room = await room_repo.get(
                db, organization_id=self.organization_id, room_id=self.room_id
            )
            member = room and await conversation_member_repo.current(
                db, conversation_id=self.room_id, user_id=self.reader_id
            )
            yield db if member else None

    async def page(
        self,
        *,
        limit: int,
        thread_id: UUID | None = None,
        search: str | None = None,
        before: int | None = None,
    ) -> RoomPage | None:
        """A window of the room, a thread or a search; `None` once the room is not theirs."""
        async with self._open() as db:
            if db is None:
                return None
            found = await reading_repo.lines(
                db,
                self.room_id,
                limit=limit + 1,
                thread_id=thread_id,
                search=search,
                before=before,
            )
        lines = found[-limit:]
        return RoomPage(lines, lines[0].ordinal if len(found) > limit else None)

    async def message(self, message_id: UUID) -> RoomLine | None:
        async with self._open() as db:
            if db is None:
                return None
            found = await reading_repo.lines(db, self.room_id, limit=1, message_id=message_id)
        return found[0] if found else None

    async def file(self, file_id: UUID) -> ChatFile | None:
        async with self._open() as db:
            return None if db is None else await reading_repo.file(db, self.room_id, file_id)
