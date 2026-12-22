"""Talking in a room (#3902): who is in the call, and what is left of it afterwards.

The sound goes from browser to browser; the platform neither hears nor keeps it. It
introduces the browsers to each other over the chat socket, says who is in the call,
and keeps the notes the people in it write. When the last of them leaves, the call
becomes a message in the room, so somebody who was not there reads what was agreed.

Who is in the call right now is in Redis beside the room's presence, with the same
heartbeat: a browser that died drops out by itself. The row holds what outlives it.
"""

import base64
import hashlib
import hmac
import logging
import secrets
import time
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
from app.core.permissions import AuthContext
from app.db.models.room_activity import RoomCall
from app.repositories import conversation_repo, room_activity_repo, room_call_repo, room_repo
from app.schemas.conversation import ChatPerson
from app.schemas.room import RoomMessagePost
from app.schemas.room_activity import MARK_TEXT_MAX, IceServer, RoomCallRead
from app.services import chat_room
from app.services.authz import PrincipalService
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
        room = await RoomService(self.db).entered(ctx, room_id, writing=True)
        # Two people pressing Call at once, or one joining as the last leaves,
        # settle one after the other.
        await room_repo.lock(self.db, room_id, organization_id=room.organization_id)
        peers = await chat_room.call_peers(str(room_id))
        if len(peers) >= PEOPLE_MAX:
            raise BadRequestError(message="This call is full", details={"max_people": PEOPLE_MAX})
        call = await room_call_repo.live(self.db, room_id)
        if call is not None and not peers:
            # Everybody's browser went without saying goodbye. When is not known.
            await self._finish(room.organization_id, call, minutes=None)
            call = None
        if call is None:
            call = await room_call_repo.start(self.db, room_id)
        await room_call_repo.take_part(self.db, call, ctx.subject_id)
        if not await chat_room.call_join(str(room_id), ctx.subject_id, socket):
            raise ExternalServiceError(message="Calls are unavailable right now")
        self._announce(room_id)
        return {peer: user_id for peer, user_id in peers.items() if peer != socket}

    async def leave(self, organization_id: UUID, room_id: UUID, socket: str) -> None:
        """Take a browser out of the call, and close the call behind the last one.

        Asks for no membership: somebody just taken out of the room leaves its call.
        """
        await room_repo.lock(self.db, room_id, organization_id=organization_id)
        await chat_room.call_leave(str(room_id), socket)
        call = await room_call_repo.live(self.db, room_id)
        if call is not None and not await chat_room.call_peers(str(room_id)):
            lasted = datetime.now(UTC) - call.started_at
            await self._finish(
                organization_id, call, minutes=max(1, round(lasted.total_seconds() / 60))
            )
        self._announce(room_id)

    async def take_notes(self, ctx: AuthContext, room_id: UUID, notes: str) -> RoomCallRead:
        """Replace the call's notes. Everybody who took part may.

        Raises:
            NotFoundError: Not this person's room, or no call is going on in it.
            AuthorizationError: They have not been in the call.
        """
        await RoomService(self.db).entered(ctx, room_id, writing=True)
        call = await room_call_repo.live(self.db, room_id)
        shown = await self.live(room_id)
        if call is None or shown is None:
            raise NotFoundError(message="No call is going on in this room")
        if ctx.subject_id not in call.participant_ids:
            raise AuthorizationError(message="Only people in the call can write its notes")
        await room_call_repo.note(self.db, call, notes.strip())
        self._announce(room_id)
        return shown.model_copy(update={"notes": call.notes})

    async def _finish(self, organization_id: UUID, call: RoomCall, *, minutes: int | None) -> None:
        """Leave the call in the room as a message of whoever joined last.

        Somebody alone who wrote nothing down held no call worth a message.
        """
        await room_call_repo.end(self.db, call, datetime.now(UTC))
        if len(call.participant_ids) < 2 and not call.notes:
            return
        people = await conversation_repo.users_by_id(self.db, call.participant_ids)
        author = await PrincipalService(self.db).for_member(
            organization_id=organization_id, user_id=call.participant_ids[-1]
        )
        if author is None:
            return
        names = ", ".join(
            ChatPerson.of(people[one]).name for one in call.participant_ids if one in people
        )
        # Figures and names only: the message is read in every language the room speaks.
        heading = f"📞 {names}" if minutes is None else f"📞 {minutes} min · {names}"
        room_id = call.conversation_id
        try:
            async with self.db.begin_nested():
                posted, _ = await RoomService(self.db).post_message(
                    author,
                    room_id,
                    RoomMessagePost(
                        content=f"{heading}\n\n{call.notes}" if call.notes else heading,
                        client_message_id=f"call:{call.id}",
                    ),
                )
        except AppException as refused:
            # Archived meanwhile, or its author gone: the call is over all the same.
            logger.info("room_call_note_refused", extra={"why": refused.message})
            return
        if call.notes:
            message = await conversation_repo.get_message_by_id(self.db, posted.id)
            if message is not None:
                await room_activity_repo.set_mark(
                    self.db,
                    message=message,
                    kind="decision",
                    text=" ".join(call.notes.split())[:MARK_TEXT_MAX],
                    marked_by=author.subject_id,
                )
        spawn_after_commit(
            self.db,
            chat_room.message(str(room_id), posted.model_dump(mode="json"), socket=""),
            name="room-call-message",
        )

    def _announce(self, room_id: UUID) -> None:
        spawn_after_commit(self.db, chat_room.activity(str(room_id)), name="room-activity")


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
