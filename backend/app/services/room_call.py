"""Talking in a room (#3902): who is in the call, and what is left of it afterwards.

The sound goes from browser to browser; the platform neither hears nor keeps it. It
introduces the browsers to each other over the chat socket, says who is in the call,
and keeps the notes the people in it write. A call is a message in the room from its
start, so everybody sees that people talk and may join; once the last of them leaves,
the same message says who took part, for how long and what they wrote down.

Who is in the call right now is in Redis beside the room's presence, with the same
heartbeat: a browser that died drops out by itself. The row holds what outlives it.
"""

import base64
import hashlib
import hmac
import logging
import secrets
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.exceptions import (
    AppException,
    AuthorizationError,
    BadRequestError,
    ExternalServiceError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext
from app.db.models.room_activity import RoomCall
from app.db.models.user import User
from app.repositories import conversation_repo, room_activity_repo, room_call_repo, room_repo
from app.schemas.conversation import ChatPerson
from app.schemas.room import RoomMessagePost
from app.schemas.room_activity import (
    CALL_NOTES_MAX,
    MARK_TEXT_MAX,
    IceServer,
    RoomCallHeld,
    RoomCallRead,
)
from app.services import chat_room
from app.services.change_feed import announce_conversation
from app.services.room import RoomService

logger = logging.getLogger(__name__)

PEOPLE_MAX = 8
"""Every browser sends its sound to every other, which past this few cannot keep up."""
TURN_CREDENTIAL_SECONDS = 6 * 3600


class RoomCallService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def live(self, room_id: UUID) -> RoomCallRead | None:
        """The call somebody is in now; `None` once the last browser has gone."""
        peers = await chat_room.call_peers(str(room_id))
        if not peers:
            return None
        call = await room_call_repo.live(self.db, room_id)
        if call is None:
            return None
        here = list(dict.fromkeys(peers.values()))
        people = await conversation_repo.users_by_id(self.db, here)
        return RoomCallRead(
            id=call.id,
            started_at=call.started_at,
            people=[ChatPerson.of(people[one]) for one in here if one in people],
            notes=call.notes,
        )

    async def join(self, ctx: AuthContext, room_id: UUID, socket: str) -> dict[str, UUID]:
        """Take part in the room's call, starting one where there is none.

        Returns the browsers already in it, which the caller connects to.

        Raises:
            NotFoundError: No such room, or this person is not in it.
            BadRequestError: The room is archived or the call is full.
            ExternalServiceError: Redis is away, so nobody could be introduced.
        """
        # Holds the room: two people pressing Call at once, or one joining as the
        # last leaves, settle one after the other.
        room = await RoomService(self.db).entered(ctx, room_id, writing=True)
        peers = await chat_room.call_peers(str(room_id))
        if peers is None:
            raise ExternalServiceError(message="Calls are unavailable right now")
        if len(peers) >= PEOPLE_MAX:
            raise BadRequestError(message="This call is full", details={"max_people": PEOPLE_MAX})
        call = await room_call_repo.live(self.db, room_id)
        if call is not None and not peers:
            # Everybody's browser went without saying goodbye. When is not known.
            await self._finish(room.organization_id, call, minutes=None)
            call = None
        starts = call is None
        if call is None:
            call = await room_call_repo.start(self.db, room_id)
        await room_call_repo.take_part(self.db, call, ctx.subject_id)
        if not await chat_room.call_join(str(room_id), ctx.subject_id, socket):
            raise ExternalServiceError(message="Calls are unavailable right now")
        if starts:
            await self._tell(ctx, room_id, call)
        self._announce(room.organization_id, room_id)
        return {peer: user_id for peer, user_id in peers.items() if peer != socket}

    async def leave(self, organization_id: UUID, room_id: UUID, socket: str) -> None:
        """Take a browser out of the call, and close the call behind the last one.

        Asks for no membership: somebody just taken out of the room leaves its call.
        """
        await room_repo.lock(self.db, room_id, organization_id=organization_id)
        await chat_room.call_leave(str(room_id), socket)
        call = await room_call_repo.live(self.db, room_id)
        # Only a roster that was read and is empty ends a call: with Redis away the
        # others may still talk, and whoever joins next settles it.
        if call is not None and await chat_room.call_peers(str(room_id)) == {}:
            lasted = datetime.now(UTC) - call.started_at
            await self._finish(
                organization_id, call, minutes=max(1, round(lasted.total_seconds() / 60))
            )
        self._announce(organization_id, room_id)

    async def end_abandoned(self, organization_id: UUID, room_id: UUID, call_id: UUID) -> bool:
        """End a call whose browsers all went without saying goodbye. False if it goes on.

        In a transaction of its own per call: the room stays locked until it commits.
        """
        if await chat_room.call_peers(str(room_id)) != {}:
            return False
        await room_repo.lock(self.db, room_id, organization_id=organization_id)
        call = await room_call_repo.live(self.db, room_id)
        # Somebody may have joined, or the last to leave ended it, before the lock.
        if call is None or call.id != call_id or await chat_room.call_peers(str(room_id)) != {}:
            return False
        await self._finish(organization_id, call, minutes=None)
        self._announce(organization_id, room_id)
        return True

    async def take_notes(
        self,
        ctx: AuthContext,
        room_id: UUID,
        notes: str,
        *,
        written_over: str | None = None,
        call_id: UUID | None = None,
    ) -> RoomCallRead:
        """Replace the call's notes. Everybody who took part may.

        `written_over` is the text the writer started from. Where somebody else has
        changed the notes since, the writer's new lines are added to theirs instead.

        Raises:
            NotFoundError: Not this person's room, or no call is going on in it.
            AuthorizationError: They have not been in the call.
            BadRequestError: Both people's notes together are too long.
        """
        room = await RoomService(self.db).entered(ctx, room_id, writing=True)
        call = await room_call_repo.live(self.db, room_id)
        shown = await self.live(room_id)
        if call is None or shown is None or call_id not in (None, call.id):
            raise NotFoundError(message="No call is going on in this room")
        if ctx.subject_id not in call.participant_ids:
            raise AuthorizationError(message="Only people in the call can write its notes")
        notes = notes.strip()
        if written_over is not None and written_over.strip() != call.notes:
            known = {*call.notes.splitlines(), *written_over.splitlines()}
            added = [line for line in notes.splitlines() if line not in known]
            notes = "\n".join([*call.notes.splitlines(), *added])
            if len(notes) > CALL_NOTES_MAX:
                raise refused_field("notes", "The call's notes are full")
        await room_call_repo.note(self.db, call, notes, by=ctx.subject_id)
        spawn_after_commit(self.db, chat_room.activity(str(room.id)), name="room-activity")
        return shown.model_copy(update={"notes": call.notes})

    async def held(self, ctx: AuthContext, room_id: UUID) -> list[RoomCallHeld]:
        """The calls this member reads of in the room, going on or over."""
        calls = await room_activity_repo.calls(self.db, room_id=room_id, reader_id=ctx.subject_id)
        people = await conversation_repo.users_by_id(
            self.db, {one for call in calls for one in call.participant_ids}
        )
        return [
            RoomCallHeld(
                id=call.id,
                message_id=call.message_id,
                started_at=call.started_at,
                minutes=call.minutes,
                people=[
                    ChatPerson.of(people[one]) for one in call.participant_ids if one in people
                ],
                notes=call.notes,
            )
            for call in calls
            if call.message_id is not None
        ]

    async def _tell(self, ctx: AuthContext, room_id: UUID, call: RoomCall) -> None:
        """Say in the room that a call began, as a message of whoever began it.

        A message, so it reaches everybody a message reaches: it is unread for whoever
        is elsewhere and stays in its place in the conversation once the call is over.
        """
        people = await conversation_repo.users_by_id(self.db, [ctx.subject_id])
        try:
            async with self.db.begin_nested():
                posted, _ = await RoomService(self.db).post_message(
                    ctx,
                    room_id,
                    RoomMessagePost(
                        content=_words(call, people), client_message_id=f"call:{call.id}"
                    ),
                )
        except AppException as refused:
            # The room's messages are full. People may still talk.
            logger.info("room_call_message_refused", extra={"why": refused.message})
            return
        await room_call_repo.announced(self.db, call, posted.id)
        spawn_after_commit(
            self.db,
            chat_room.message(str(room_id), posted.model_dump(mode="json"), socket=""),
            name="room-call-message",
        )

    async def _finish(self, organization_id: UUID, call: RoomCall, *, minutes: int | None) -> None:
        """End the call, and write into its message who took part, for how long and the notes."""
        await room_call_repo.end(self.db, call, datetime.now(UTC), minutes=minutes)
        message = (
            await conversation_repo.get_message_by_id(self.db, call.message_id)
            if call.message_id is not None
            else None
        )
        if message is None or message.room_removed:
            return
        people = await conversation_repo.users_by_id(self.db, call.participant_ids)
        if not call.notes:
            message.content = _words(call, people)
            return
        full = f"{_words(call, people)}\n\n{call.notes}"
        room = await room_repo.get(
            self.db, organization_id=organization_id, room_id=call.conversation_id
        )
        fits = room is not None and await room_repo.reserve_post(
            self.db,
            room,
            size=len(call.notes.encode()),
            limit=settings.ROOM_MAX_STORAGE_BYTES_PER_ORGANIZATION,
        )
        message.content = full if fits else _words(call, people)
        writer = call.notes_by
        if writer is not None:
            await room_activity_repo.set_mark(
                self.db,
                message=message,
                kind="decision",
                text=" ".join(call.notes.split())[:MARK_TEXT_MAX],
                marked_by=writer,
                # Somebody may have written down what was agreed while they talked.
                again=False,
            )

    def _announce(self, organization_id: UUID, room_id: UUID) -> None:
        """Tell whoever has the room open, and every list the room is in, who talks in it."""
        spawn_after_commit(self.db, chat_room.activity(str(room_id)), name="room-activity")
        announce_conversation(
            self.db, organization_id=organization_id, conversation_id=room_id, actor_user_id=None
        )


def _words(call: RoomCall, people: Mapping[UUID, User]) -> str:
    """The call in one line, for whatever reads the message and draws no call.

    Figures and names only: it is read in every language the room speaks.
    """
    names = ", ".join(
        ChatPerson.of(people[one]).name for one in call.participant_ids if one in people
    )
    return f"📞 {names}" if call.minutes is None else f"📞 {call.minutes} min · {names}"


def ice_servers() -> list[IceServer]:
    """How browsers on different networks find each other, as this deployment set it up.

    A TURN relay's password is made for one call and ends with the day, so the secret
    it is made from never leaves the server (the relay checks it the same way).
    """
    servers = []
    if settings.ROOM_CALL_STUN_URLS:
        servers.append(IceServer(urls=settings.ROOM_CALL_STUN_URLS))
    if settings.ROOM_CALL_TURN_URLS and settings.ROOM_CALL_TURN_SECRET:
        username = f"{int(time.time()) + TURN_CREDENTIAL_SECONDS}:{secrets.token_hex(8)}"
        # SHA-1 is what the TURN REST credential scheme, and coturn, compute.
        signed = hmac.new(
            settings.ROOM_CALL_TURN_SECRET.encode(), username.encode(), hashlib.sha1
        ).digest()
        servers.append(
            IceServer(
                urls=settings.ROOM_CALL_TURN_URLS,
                username=username,
                credential=base64.b64encode(signed).decode(),
            )
        )
    return servers
