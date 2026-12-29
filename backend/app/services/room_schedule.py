"""A person's message to a room, sent later in their name (#3902).

The row waits and the job names it, so cancelling is deleting the row. What it may
do is decided when it is sent, not when it was written: its author has to be in the
room then, and the room open for writing.
"""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_after_commit
from app.core.exceptions import AppException, BadRequestError, NotFoundError
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext
from app.repositories import organization_repo, room_schedule_repo, user_repo
from app.schemas.mention import MentionRequest
from app.schemas.room import RoomMessagePost
from app.schemas.room_activity import RoomScheduledPostCreate, RoomScheduledPostRead
from app.services import chat_room
from app.services.authz import PrincipalService
from app.services.background_jobs import enqueue
from app.services.conversation_mentions import ConversationMentionService
from app.services.room import RoomService
from app.worker.jobs import SEND_ROOM_POST, SendRoomPost

logger = logging.getLogger(__name__)

WAITING_MAX = 50
"""How many messages one person may have waiting in one room."""
LATEST = timedelta(days=365)


class RoomScheduleService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def waiting(self, ctx: AuthContext, room_id: UUID) -> list[RoomScheduledPostRead]:
        """The caller's own waiting posts in a room they were found to be in."""
        rows = await room_schedule_repo.waiting(
            self.db, room_id=room_id, author_id=ctx.subject_id, limit=WAITING_MAX
        )
        return [RoomScheduledPostRead.model_validate(row) for row in rows]

    async def schedule(
        self, ctx: AuthContext, room_id: UUID, data: RoomScheduledPostCreate
    ) -> list[RoomScheduledPostRead]:
        """Keep a message until `send_at`. Only its author sees that it waits.

        Raises:
            NotFoundError: No such room, or this person is not in it.
            BadRequestError: The room is archived, the time has passed or is too far
                away, or too many already wait.
        """
        await RoomService(self.db).entered(ctx, room_id, writing=True)
        now = datetime.now(UTC)
        if not now < data.send_at <= now + LATEST:
            raise refused_field("send_at", "Choose a time within the next year")
        if len(await self.waiting(ctx, room_id)) >= WAITING_MAX:
            raise BadRequestError(message="Too many messages already wait in this room")
        post = await room_schedule_repo.add(
            self.db,
            organization_id=ctx.organization_id,
            room_id=room_id,
            author_id=ctx.subject_id,
            content=data.content,
            mentioned_ids=list(dict.fromkeys(data.mentioned_ids)),
            send_at=data.send_at,
        )
        await enqueue(
            self.db,
            SEND_ROOM_POST,
            SendRoomPost(post_id=post.id),
            organization_id=ctx.organization_id,
            run_after=data.send_at,
            dedupe_key=f"room-post:{post.id}",
        )
        return await self.waiting(ctx, room_id)

    async def cancel(
        self, ctx: AuthContext, room_id: UUID, post_id: UUID
    ) -> list[RoomScheduledPostRead]:
        """Take a waiting message back, or clear one that could not be sent.

        Raises:
            NotFoundError: It is gone, already sent, or somebody else's.
        """
        await RoomService(self.db).entered(ctx, room_id)
        post = await room_schedule_repo.lock(self.db, post_id)
        if post is None or post.conversation_id != room_id or post.author_id != ctx.subject_id:
            raise NotFoundError(message="Scheduled message not found")
        await room_schedule_repo.remove(self.db, post)
        return await self.waiting(ctx, room_id)

    async def send(self, post_id: UUID) -> None:
        """Send a post whose hour came, as its author is now.

        The message, its notices and the post's removal commit together, so a job
        run twice sends once. A refusal the author can read stays on the post.
        """
        post = await room_schedule_repo.lock(self.db, post_id)
        if post is None or post.refusal is not None:
            return
        room_id = post.conversation_id
        ctx = await PrincipalService(self.db).for_deferred_member(
            organization_id=post.organization_id, user_id=post.author_id
        )
        author = await user_repo.get_by_id(self.db, post.author_id)
        if ctx is None or author is None:
            # Out of the organization, and so of its rooms: nobody is left to tell.
            await room_schedule_repo.remove(self.db, post)
            return
        if not await organization_repo.rooms_enabled(self.db, post.organization_id):
            # Rooms are off for the organization, so the room is not gone: say that,
            # and the author can schedule the message again once Rooms are back on.
            await room_schedule_repo.refuse(self.db, post, "Rooms were disabled when this was due")
            return
        refs = [MentionRequest(kind="member", id=str(one)) for one in post.mentioned_ids]
        mentions = ConversationMentionService(self.db)
        try:
            async with self.db.begin_nested():
                posted, _ = await RoomService(self.db).post_message(
                    ctx,
                    room_id,
                    RoomMessagePost(content=post.content),
                    mentions=await mentions.people(ctx.organization_id, refs),
                )
        except AppException as refused:
            logger.info("room_scheduled_post_refused", extra={"post_id": str(post_id)})
            await room_schedule_repo.refuse(self.db, post, refused.message)
        else:
            if refs:
                await mentions.deliver(
                    author=author,
                    organization_id=ctx.organization_id,
                    conversation_id=room_id,
                    message_id=posted.id,
                    text=posted.content,
                    refs=refs,
                )
            await room_schedule_repo.remove(self.db, post)
            spawn_after_commit(
                self.db,
                chat_room.message(str(room_id), posted.model_dump(mode="json"), socket=""),
                name="room-scheduled-message",
            )
        spawn_after_commit(self.db, chat_room.activity(str(room_id)), name="room-activity")
