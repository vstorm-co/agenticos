"""Rooms: conversations people share by membership (#3902).

A room is a `Conversation` with `kind = 'room'`. Membership is the whole of its
access: members read it and write in it, and its `owner` members manage it.
A member's message is their own words, answered by nobody: it arrives over the
chat socket as a `room_message` frame and is written by `post_message`. An open room differs from a private one only in that
anybody in the organization may find it and join it themselves; reading still
waits for joining.

A room nobody may see answers as missing, in every call here: "you may not see
this" would tell somebody outside a private room that it exists.
"""

from collections.abc import Collection, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import Literal
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.locks import LockScope, hold_subject
from app.db.models.agent_run import AgentRun, RunSurface
from app.db.models.chat_file import ChatFile
from app.db.models.conversation import Conversation, Message
from app.db.models.conversation_member import ConversationMember
from app.db.updates import writable
from app.repositories import (
    conversation_member_repo,
    conversation_repo,
    eval_run_repo,
    member_repo,
    room_repo,
    user_repo,
)
from app.repositories import organization as organization_repo
from app.schemas.conversation import ChatPerson, MessageRead
from app.schemas.file import FileUploadResponse
from app.schemas.mention import Mentionable
from app.schemas.room import (
    RoomCreate,
    RoomDirect,
    RoomLinkPreview,
    RoomList,
    RoomMemberList,
    RoomMemberRead,
    RoomMembersAdd,
    RoomMessagePost,
    RoomRead,
    RoomUpdate,
)
from app.services import chat_room, rate_limit
from app.services.authz import PrincipalService
from app.services.background_jobs import enqueue
from app.worker.jobs import TELL_ROOM, TellRoom

OWNER = "owner"
MEMBER = "member"

# Charge small posts and each mention for row overhead, as for chat forks.
SEEN_WITHIN = timedelta(seconds=5)
"""How long a message waits before phones hear of it, so whoever has the room open has read it."""
_POST_ROW_BYTES = 1024

_LEAVES_WITH_THE_ORGANIZATION = "Everybody in the organization is in this room"

_REQUIRED = {
    "name": "A room needs a name",
    "visibility": "A room is open or private",
    "is_archived": "A room is archived or it is not",
}


async def hidden_room_sources(
    db: AsyncSession, ctx: AuthContext, ids: Collection[UUID | None] | None
) -> bool:
    """Generated text can include any part of a room used in its prompt."""
    return ids is not None and await conversation_member_repo.missing_source_room(
        db, organization_id=ctx.organization_id, user_id=ctx.user_id, room_ids=ids
    )


async def room_input_hidden(db: AsyncSession, ctx: AuthContext, run: AgentRun) -> bool:
    """A run can quote a room directly, through a task made from it, or an evaluation."""
    if (
        run.surface == RunSurface.EVAL.value or run.source_room_ids
    ) and await eval_run_repo.hidden_room_source(
        db,
        run.id,
        organization_id=ctx.organization_id,
        user_id=ctx.user_id,
        source_room_ids=run.source_room_ids,
    ):
        return True
    if run.conversation_id is None:
        return run.was_in_room is True
    return not await conversation_repo.may_review_transcript(
        db,
        run.conversation_id,
        organization_id=ctx.organization_id,
        reader_id=ctx.user_id,
    )


class RoomService:
    """Create rooms, decide who is in them, and say which a person may see."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @staticmethod
    async def _limit_changes(ctx: AuthContext) -> None:
        # Joining, inviting and editing can all fan out to the same sockets.
        await rate_limit.require_write_budget(
            surface="room_change",
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            member_limit=rate_limit.Limit(attempts=30),
            organization_limit=rate_limit.Limit(attempts=300),
        )

    def _announce(self, room: Conversation, *, previously_open: bool = False) -> None:
        from app.services.change_feed import announce_room

        # Removing a formerly open listing must also refresh nonmembers.
        announce_room(
            self.db,
            organization_id=room.organization_id,
            private_id=None if previously_open or room.visibility == "open" else room.id,
        )

    async def _require_enabled(self, organization_id: UUID) -> None:
        if not await organization_repo.rooms_enabled(self.db, organization_id):
            raise AuthorizationError(message="Rooms are disabled for this organization")

    async def create(self, ctx: AuthContext, data: RoomCreate) -> RoomRead:
        """Open a room with its creator as its owner and the people named in it.

        The gate on `rooms:create` is the route's; who may be put in the room is
        decided here: active members of the organization, and nobody else.

        Raises:
            AlreadyExistsError: Another open room in the organization has this name.
            BadRequestError: An invitee is outside the organization or a room quota is full.
            RateLimitError: Too many attempts by the creator or organization.
        """
        await self._require_enabled(ctx.organization_id)
        creator = ctx.subject_id
        await rate_limit.require_write_budget(
            surface="room_create",
            organization_id=ctx.organization_id,
            user_id=creator,
            member_limit=rate_limit.Limit(attempts=10, window_seconds=3600),
            organization_limit=rate_limit.Limit(attempts=100, window_seconds=3600),
        )
        invited = [user_id for user_id in dict.fromkeys(data.member_ids) if user_id != creator]
        await self._require_colleagues(ctx, [creator, *invited], field="member_ids")
        total, by_creator = await room_repo.creation_counts(
            self.db, organization_id=ctx.organization_id, creator_id=creator
        )
        if (
            total >= settings.ROOMS_MAX_PER_ORGANIZATION
            or by_creator >= settings.ROOMS_MAX_PER_MEMBER
        ):
            raise BadRequestError(
                message="Room creation limit reached. Contact your administrator."
            )
        if data.visibility == "open":
            await self._require_free_name(ctx.organization_id, data.name)
        try:
            async with self.db.begin_nested():
                room = await room_repo.create(
                    self.db,
                    organization_id=ctx.organization_id,
                    creator_id=creator,
                    name=data.name,
                    description=data.description,
                    visibility=data.visibility,
                )
        except IntegrityError as exc:
            # Another request took the name between the check and the insert.
            raise _name_taken(data.name) from exc
        await conversation_member_repo.add(
            self.db,
            organization_id=ctx.organization_id,
            conversation_id=room.id,
            roles={creator: OWNER, **dict.fromkeys(invited, MEMBER)},
        )
        self._announce(room)
        return await self._read(ctx, room)

    async def join_global(self, organization_id: UUID, user_id: UUID | None = None) -> None:
        """Put somebody new to the organization in the room everybody there is in.

        The room is made with everybody already in the organization when it has none
        yet: with the organization, or with the second person of a personal one. Its
        owners are the organization's. Only somebody new, given as `user_id`, is said
        to have joined.
        """
        room = await room_repo.global_room(self.db, organization_id)
        made = False
        if room is None:
            await hold_subject(self.db, LockScope.ROOM_CREATION_PER_ORG, organization_id)
            room = await room_repo.global_room(self.db, organization_id)
        if room is None:
            room = await room_repo.create_global(self.db, organization_id)
            made = True
        else:
            # Before the memberships, which hold the row more weakly: two people joining
            # at once would each wait for the other to say so in the room.
            await room_repo.lock(self.db, room.id, organization_id=organization_id)
        people = await member_repo.roles_in(
            self.db, organization_id=organization_id, user_id=None if made else user_id
        )
        added = await conversation_member_repo.add(
            self.db,
            organization_id=organization_id,
            conversation_id=room.id,
            roles={
                person: OWNER if role == OrgRoleName.OWNER else MEMBER
                for person, role in people.items()
            },
            # Everybody there is writes in it: a phone hears of it only when asked to.
            muted=True,
        )
        self._announce(room)
        if user_id is not None and user_id in added:
            await self._note(room, [user_id], "joined")

    async def hand_over_global(
        self, organization_id: UUID, *, from_user_id: UUID, to_user_id: UUID
    ) -> None:
        """Give the organization's own room to its new owner, with the organization."""
        room = await room_repo.global_room(self.db, organization_id)
        if room is None:
            return
        await room_repo.lock(self.db, room.id, organization_id=organization_id)
        for user_id, role in ((from_user_id, MEMBER), (to_user_id, OWNER)):
            member = await conversation_member_repo.current(
                self.db, conversation_id=room.id, user_id=user_id
            )
            if member is not None:
                await conversation_member_repo.set_role(self.db, member, role=role)
        self._announce(room)

    async def _note(
        self, room: Conversation, user_ids: Collection[UUID], event: Literal["joined", "left"]
    ) -> None:
        """Say in the room that people joined or left it.

        A message of the room's, not of a person's: nobody has it unread, it answers
        no search, and no agent reads it. Whom it is about is its author, so their name
        is read as it is now and goes with their account.
        """
        if not user_ids or not await organization_repo.rooms_enabled(self.db, room.organization_id):
            return
        for user_id in user_ids:
            message = await conversation_repo.create_message(
                self.db,
                conversation_id=room.id,
                role="system",
                content=f"{event.capitalize()} the room",
                parts=[{"type": "room_event", "status": event}],
                author_user_id=user_id,
            )
            read = await self._posted(message, user_id)
            spawn_after_commit(
                self.db,
                chat_room.message(str(room.id), read.model_dump(mode="json"), socket=""),
                name="room-membership",
            )

    async def direct(self, ctx: AuthContext, user_id: UUID) -> RoomRead:
        """The conversation this person has with one colleague, begun if there is none.

        A private room of exactly two: neither owns it, so nobody can rename it, open
        it or put a third person in. There is one per pair, whoever writes first.

        Raises:
            BadRequestError: They named themselves or somebody outside the organization.
            RateLimitError: Too many begun by this person or the organization.
        """
        await self._require_enabled(ctx.organization_id)
        me = ctx.subject_id
        if user_id == me:
            raise refused_field("user_id", "Choose somebody else")
        await rate_limit.require_write_budget(
            surface="room_direct",
            organization_id=ctx.organization_id,
            user_id=me,
            member_limit=rate_limit.Limit(attempts=30),
            organization_limit=rate_limit.Limit(attempts=300),
        )
        pair = sorted([me, user_id])
        await self._require_colleagues(ctx, pair, field="user_id")
        key = ":".join(str(one) for one in pair)
        room = await room_repo.direct(self.db, organization_id=ctx.organization_id, key=key)
        if room is None:
            people = await conversation_repo.users_by_id(self.db, pair)
            try:
                async with self.db.begin_nested():
                    room = await room_repo.create_direct(
                        self.db,
                        organization_id=ctx.organization_id,
                        key=key,
                        title=", ".join(ChatPerson.of(people[one]).name for one in pair)[:255],
                    )
            except IntegrityError:
                # The other person began it at the same moment.
                room = await room_repo.direct(self.db, organization_id=ctx.organization_id, key=key)
                if room is None:
                    raise
        # Somebody who left the organization and came back finds the conversation again.
        joined = await conversation_member_repo.add(
            self.db,
            organization_id=ctx.organization_id,
            conversation_id=room.id,
            roles=dict.fromkeys(pair, MEMBER),
        )
        if room.is_archived:
            room = await room_repo.update(self.db, room, values={"is_archived": False})
        if joined:
            self._announce(room)
        return await self._read(ctx, room)

    async def write_direct(self, ctx: AuthContext, data: RoomDirect) -> RoomRead:
        """Open the conversation with a colleague and say `data.message` there, if any.

        For a request sent from another page, such as asking an administrator for a
        model: the words arrive as an ordinary message, with its notices.

        Raises:
            BadRequestError: They named themselves or somebody outside the organization.
            RateLimitError: Too many begun by this person or the organization.
        """
        room = await self.direct(ctx, data.user_id)
        if data.message is None:
            return room
        posted, inserted = await self.post_message(
            ctx,
            room.id,
            RoomMessagePost(content=data.message, client_message_id=data.client_message_id),
        )
        if inserted:
            spawn_after_commit(
                self.db,
                chat_room.message(str(room.id), posted.model_dump(mode="json"), socket=""),
                name="room-direct-message",
            )
        return room

    async def list_rooms(
        self,
        ctx: AuthContext,
        *,
        include_archived: bool = False,
        joined: bool | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> RoomList:
        """The rooms this person is in, and the open ones they may join."""
        await self._require_enabled(ctx.organization_id)
        rooms, total = await room_repo.listing(
            self.db,
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            include_archived=include_archived,
            joined=joined,
            skip=skip,
            limit=limit,
        )
        items = await self._read_many(ctx, rooms)
        return RoomList(items=items, total=total)

    async def get(self, ctx: AuthContext, room_id: UUID) -> RoomRead:
        """One room, for a member or, while it is open, for anybody who may join it.

        Raises:
            NotFoundError: No such room, or one this person may not see.
        """
        room, _ = await self._visible(ctx, room_id)
        return await self._read(ctx, room)

    async def update(self, ctx: AuthContext, room_id: UUID, data: RoomUpdate) -> RoomRead:
        """Rename, describe, open, close or archive a room.

        Its owners change all of it. An administrator (`org:settings`) may
        archive or restore an open room they are not in, and change
        nothing else about it.

        Raises:
            NotFoundError: No such room, or one this person may not see.
            AuthorizationError: They see it and may not change this.
            AlreadyExistsError: Another open room already has the new name.
        """
        # A null sent for one of these asks to remove what a room cannot be
        # without; it is refused by name rather than dropped as `writable` would.
        for field, message in _REQUIRED.items():
            if field in data.model_fields_set and getattr(data, field) is None:
                raise refused_field(field, message)
        values = writable(data, over=Conversation)
        if not values:
            return await self.get(ctx, room_id)
        await self._limit_changes(ctx)
        await room_repo.lock(self.db, room_id, organization_id=ctx.organization_id)
        room = await self._room(ctx, room_id)
        administers = (
            room.visibility == "open"
            and set(values) == {"is_archived"}
            and PrincipalService.holds(ctx, Perm.ORG_SETTINGS)
        )
        member = await conversation_member_repo.current(
            self.db, conversation_id=room_id, user_id=ctx.subject_id
        )
        if member is None and (room.visibility != "open" or (room.is_archived and not administers)):
            raise _missing(room_id)
        if not administers:
            _require_owner(member, room)
        if room.is_global and not {"is_archived", "visibility"}.isdisjoint(values):
            field = "is_archived" if "is_archived" in values else "visibility"
            raise refused_field(field, "The organization's own room stays open to everybody")
        if (
            values.get("is_archived") is False
            and room.is_archived
            and await conversation_member_repo.longest_present(self.db, conversation_id=room.id)
            is None
        ):
            raise refused_field("is_archived", "An empty room must remain archived")
        previously_open = room.visibility == "open"
        if "name" in values:
            values["title"] = values.pop("name")
        if all(getattr(room, field) == value for field, value in values.items()):
            return await self._read(ctx, room)
        title = values.get("title", room.title)
        if values.get("visibility", room.visibility) == "open" and (
            "title" in values or not previously_open
        ):
            await self._require_free_name(ctx.organization_id, title, excluding=room.id)
        try:
            async with self.db.begin_nested():
                room = await room_repo.update(self.db, room, values=values)
        except IntegrityError as exc:
            raise _name_taken(title) from exc
        self._announce(room, previously_open=previously_open)
        return await self._read(ctx, room)

    async def members(self, ctx: AuthContext, room_id: UUID) -> RoomMemberList:
        """Who is in a room. Its members' to read, as everything said in it is.

        Raises:
            NotFoundError: No such room, or this person is not in it.
        """
        room, member = await self._visible(ctx, room_id)
        if member is None:
            raise _missing(room_id)
        return await self._members(room)

    async def add_members(
        self, ctx: AuthContext, room_id: UUID, data: RoomMembersAdd
    ) -> RoomMemberList:
        """Put colleagues in a room. Its owners do; somebody already in it stays as they are.

        Raises:
            NotFoundError: No such room, or one this person may not see.
            AuthorizationError: They are not one of its owners.
            BadRequestError: Somebody named is not in the organization.
        """
        await self._limit_changes(ctx)
        room, member = await self._visible(ctx, room_id)
        _require_owner(member, room)
        wanted = list(dict.fromkeys(data.user_ids))
        await self._require_colleagues(ctx, wanted, field="user_ids")
        # Lock users and organization memberships before rooms, as departures do.
        # The owner may have left since we checked before looking up invitees.
        await room_repo.lock(self.db, room_id, organization_id=ctx.organization_id)
        room, member = await self._visible(ctx, room_id)
        _require_owner(member, room)
        added = await conversation_member_repo.add(
            self.db,
            organization_id=ctx.organization_id,
            conversation_id=room.id,
            roles=dict.fromkeys(wanted, MEMBER),
        )
        if added:
            self._announce(room)
            await self._note(room, [one for one in wanted if one in added], "joined")
        return await self._members(room)

    async def remove_member(self, ctx: AuthContext, room_id: UUID, user_id: UUID) -> None:
        """Take somebody out of a room. Its owners do; leaving yourself is `leave`.

        Raises:
            NotFoundError: No such room, one this person may not see, or nobody
                by that id in it.
            AuthorizationError: They are not one of its owners.
            BadRequestError: They named themselves.
        """
        await self._limit_changes(ctx)
        await room_repo.lock(self.db, room_id, organization_id=ctx.organization_id)
        room, member = await self._visible(ctx, room_id)
        _require_owner(member, room)
        if user_id == ctx.subject_id:
            raise refused_field("user_id", "Leave the room instead of removing yourself")
        if room.is_global:
            raise BadRequestError(message=_LEAVES_WITH_THE_ORGANIZATION)
        target = await conversation_member_repo.current(
            self.db, conversation_id=room.id, user_id=user_id
        )
        if target is None:
            raise NotFoundError(
                message="Not in this room", details={"room_id": room.id, "user_id": user_id}
            )
        await self._remove(target)
        self._announce(room)
        await self._note(room, [user_id], "left")

    async def join(self, ctx: AuthContext, room_id: UUID) -> RoomRead:
        """Join an open room. Somebody already in it is answered with the room.

        Raises:
            NotFoundError: No such room, a private one, or one that is archived.
        """
        await self._limit_changes(ctx)
        # Under the room's lock, so a last person leaving at the same moment
        # either archives the room first and this is refused, or comes second
        # and hands the room to whoever is in it.
        await self._require_colleagues(ctx, [ctx.subject_id], field="user_id")
        await room_repo.lock(self.db, room_id, organization_id=ctx.organization_id)
        room, _ = await self._visible(ctx, room_id)
        added = await conversation_member_repo.add(
            self.db,
            organization_id=ctx.organization_id,
            conversation_id=room.id,
            roles={ctx.subject_id: MEMBER},
        )
        if added:
            self._announce(room)
            await self._note(room, [ctx.subject_id], "joined")
        return await self._read(ctx, room)

    async def mute(self, ctx: AuthContext, room_id: UUID, *, muted: bool) -> RoomRead:
        """Choose whether the caller's phone and browser say what is written in the room.

        A message naming them is told either way, and it stays unread in the console.

        Raises:
            NotFoundError: The caller is not in the room, or there is no such room.
        """
        room, member = await self._visible(ctx, room_id)
        if member is None:
            raise _missing(room_id)
        await conversation_member_repo.set_muted(self.db, member, muted=muted)
        return await self._read(ctx, room)

    async def leave(self, ctx: AuthContext, room_id: UUID) -> None:
        """Leave a room.

        A room is never left without an owner while anybody is in it: when its
        owner leaves, whoever joined first takes over. When nobody is left the
        room is archived, so it stays for whoever must read it later rather than
        vanishing with its last member.

        Raises:
            NotFoundError: No such room, or this person is not in it.
        """
        await self._limit_changes(ctx)
        room, member = await self._visible(ctx, room_id)
        if member is None:
            raise _missing(room_id)
        if room.direct_key is not None:
            raise BadRequestError(message="A conversation between two people cannot be left")
        if room.is_global:
            raise BadRequestError(message=_LEAVES_WITH_THE_ORGANIZATION)
        await self._step_out(room, member)

    async def remove_message(
        self, ctx: AuthContext, room_id: UUID, message_id: UUID, *, everyone: bool
    ) -> list[UUID]:
        """Hide an entire answer for this reader or withdraw it for the room.

        Answers with every message that went: an answer is several rows."""
        from app.services.file_storage import delete_files_best_effort

        await room_repo.lock(self.db, room_id, organization_id=ctx.organization_id)
        room, member = await self._visible(ctx, room_id)
        if member is None:
            raise _missing(room_id)
        message = await conversation_repo.get_message_by_id(self.db, message_id)
        if (
            message is None
            or message.conversation_id != room_id
            or message.role not in {"user", "assistant"}
        ):
            raise NotFoundError(message="Message not found in this room")
        if everyone and (message.role != "user" or message.author_user_id != ctx.subject_id):
            _require_owner(member, room)
        if message.room_removed:
            return [message.id]
        await rate_limit.require_write_budget(
            surface="room_remove",
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            member_limit=rate_limit.Limit(attempts=60),
            organization_limit=rate_limit.Limit(attempts=600),
        )
        segments = await conversation_repo.answer_segments(self.db, message)
        ids = [row.id for row in segments]
        if everyone:
            paths = await conversation_repo.withdraw_room_messages(self.db, segments)
            if paths:
                spawn_after_commit(self.db, delete_files_best_effort(paths), name="room-unlink")
        else:
            await room_repo.hide_for(self.db, ids, ctx.subject_id)
        spawn_after_commit(
            self.db,
            chat_room.removed(str(room_id), ids, None if everyone else ctx.subject_id),
            name="room-removed",
        )
        return ids

    async def preview_link(self, ctx: AuthContext, room_id: UUID, url: str) -> RoomLinkPreview:
        """A recipient must open a preview before any request leaves the room."""
        from app.services.room_link import read_preview

        _, member = await self._visible(ctx, room_id)
        if member is None:
            raise _missing(room_id)
        await rate_limit.require_write_budget(
            surface="room_preview",
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            member_limit=rate_limit.Limit(attempts=15),
            organization_limit=rate_limit.Limit(attempts=150),
        )
        return await read_preview(url)

    async def upload_file(
        self, ctx: AuthContext, room_id: UUID, name: str, mime: str | None, data: bytes
    ) -> FileUploadResponse:
        """Stage a file without invoking a model or the organization's external parser."""
        from app.services.artifact_files import media_type
        from app.services.attachment_reading import AttachmentReader
        from app.services.file_limits import check_single_upload
        from app.services.file_storage import get_file_storage
        from app.services.file_upload import FileUploadService

        room, member = await self._visible(ctx, room_id)
        if member is None or room.is_archived:
            raise _missing(room_id)
        await rate_limit.require_write_budget(
            surface="room_upload",
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            member_limit=rate_limit.Limit(attempts=30),
            organization_limit=rate_limit.Limit(attempts=300),
        )
        if not name or len(name) > 255 or any(c in "/\\" or not c.isprintable() for c in name):
            raise refused_field("file", "Invalid attachment name")
        if not data or len(data) > settings.CHAT_MAX_UPLOAD_SIZE_MB * 1024 * 1024:
            raise refused_field("file", "Attachment is empty or too large")
        try:
            media = media_type(PurePosixPath(name).suffix.lower(), data)
        except ValueError as exc:
            raise refused_field("file", "Invalid audio or video file") from exc
        uploads = FileUploadService(self.db)
        if media:
            await check_single_upload(self.db, len(data))
            path = await get_file_storage().save(str(ctx.subject_id), name, data)
            row = await uploads.create_chat_file(
                user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                filename=name,
                storage_path=path,
                size=len(data),
                mime_type=media,
                file_type=media.split("/")[0],
            )
        else:
            row = await uploads.upload(
                user_id=ctx.subject_id,
                organization_id=ctx.organization_id,
                file_data=data,
                filename=name,
                content_type=mime,
                reader=AttachmentReader(kind="none"),
            )
        return FileUploadResponse.of(row, preview=None)

    async def post_message(
        self,
        ctx: AuthContext,
        room_id: UUID,
        data: RoomMessagePost,
        *,
        mentions: list[Mentionable] | None = None,
    ) -> tuple[MessageRead, bool]:
        """Return the saved message and whether this attempt inserted it.

        The room lock serializes reconnects with a post still committing.
        Only a new post is broadcast and sends mention notifications.

        A person's words with them as the author: no agent, run or model, so
        nothing is spent and nothing reads it but the room's members. Posting
        is reading's twin, the membership alone; an open room is joined first.

        `mentions` are the teammates the message names, already resolved
        against the organization by the caller; they are kept on the message for
        the transcript, and telling them is the caller's, after the commit.

        Raises:
            NotFoundError: The caller is not in the room, or there is no such room.
            BadRequestError: The room is archived, the reply is invalid, or the
                organization has reached its room message storage limit.
        """
        await room_repo.lock(self.db, room_id, organization_id=ctx.organization_id)
        room = await self._room(ctx, room_id)
        member = await conversation_member_repo.current(
            self.db, conversation_id=room.id, user_id=ctx.subject_id
        )
        if member is None:
            raise _missing(room_id)
        if room.is_archived:
            # Archiving says the room is finished; a message would reopen it.
            raise BadRequestError(message="This room is archived", details={"room_id": room.id})
        thread: UUID | None = None
        quoted: UUID | None = None
        passage: str | None = None
        if data.reply_to_message_id is not None:
            answered = await conversation_repo.get_message_by_id(self.db, data.reply_to_message_id)
            if answered is None or answered.conversation_id != room.id or answered.role == "system":
                raise refused_field("reply_to_message_id", "Reply to a message in this room")
            thread = thread_root(answered)
            quoted = quoted_reply(answered)
            from app.services.conversation import accepted_passage

            passage = accepted_passage(answered, data.quoted_excerpt)
            if await self.thread_agent(ctx.organization_id, room.id, thread) is not None:
                # Its agent answers every reply in it, so people's words there would
                # be a question nobody is asked; the console sends them as one.
                raise refused_field(
                    "reply_to_message_id", "A reply in an agent's thread is a question to it"
                )
        elif data.quoted_excerpt:
            raise refused_field(
                "quoted_excerpt", "Quote a passage of the message this turn answers"
            )
        if data.client_message_id is not None:
            saved = await room_repo.post_by_client_id(
                self.db, room_id=room.id, author_id=ctx.subject_id, client_id=data.client_message_id
            )
            if saved is not None:
                if (
                    saved.content != data.content
                    or saved.room_removed
                    or saved.reply_to_message_id != thread
                    or saved.quoted_message_id != quoted
                    or saved.quoted_excerpt != passage
                    or {item.id for item in saved.files} != set(data.file_ids)
                ):
                    raise refused_field("client_message_id", "This message id is already in use")
                return await self._posted(saved, ctx.subject_id), False
        from app.services.conversation import ConversationService

        conversation = ConversationService(self.db)
        ids = [str(file_id) for file_id in data.file_ids]
        attachments = (
            await conversation.room_uploads(
                ids, user_id=ctx.subject_id, organization_id=ctx.organization_id
            )
            if ids
            else []
        )
        await self._charge(
            room,
            content=data.content,
            quoted_excerpt=passage,
            files=attachments,
            client_id=data.client_message_id,
            mentions=mentions or (),
        )
        message = await conversation_repo.create_message(
            self.db,
            conversation_id=room.id,
            role="user",
            content=data.content,
            client_message_id=data.client_message_id,
            parts=[
                {
                    "type": "mention",
                    "mention_kind": named.kind,
                    "mention_id": named.id,
                    "text": named.name,
                }
                for named in mentions or []
            ]
            or None,
            author_user_id=ctx.subject_id,
            reply_to_message_id=thread,
            quoted_message_id=quoted,
            quoted_excerpt=passage,
        )

        if data.file_ids:
            await conversation.link_files_to_message(message.id, ids, user_id=ctx.subject_id)
            await self.db.refresh(message, ["files"])

        # Imported here: the conversation service reaches membership, which
        # reaches this module when a person leaves an organization.
        from app.services.change_feed import announce_conversation

        announce_conversation(
            self.db,
            organization_id=ctx.organization_id,
            conversation_id=room.id,
            actor_user_id=ctx.subject_id,
        )
        await enqueue(
            self.db,
            TELL_ROOM,
            TellRoom(organization_id=ctx.organization_id, message_id=message.id),
            organization_id=ctx.organization_id,
            run_after=datetime.now(UTC) + SEEN_WITHIN,
        )
        return await self._posted(message, ctx.subject_id), True

    async def charge_prompt(
        self,
        organization_id: UUID,
        room_id: UUID,
        *,
        content: str,
        files: Sequence[ChatFile],
        client_id: str | None,
        mentions: Sequence[Mentionable],
        quoted_excerpt: str | None = None,
    ) -> None:
        """Count a question asked of an agent in a room as the message it is.

        Raises:
            NotFoundError: The room is gone.
            BadRequestError: The organization has reached its room message storage limit.
        """
        await room_repo.lock(self.db, room_id, organization_id=organization_id)
        if not await organization_repo.rooms_enabled(self.db, organization_id):
            raise _missing(room_id)
        room = await room_repo.get(self.db, organization_id=organization_id, room_id=room_id)
        if room is None:
            raise _missing(room_id)
        await self._charge(
            room,
            content=content,
            files=files,
            client_id=client_id,
            mentions=mentions,
            quoted_excerpt=quoted_excerpt,
        )

    async def _charge(
        self,
        room: Conversation,
        *,
        content: str,
        files: Sequence[ChatFile],
        client_id: str | None,
        mentions: Sequence[Mentionable],
        quoted_excerpt: str | None,
    ) -> None:
        size = (
            _POST_ROW_BYTES
            + len(content.encode())
            + len((quoted_excerpt or "").encode())
            + sum(file.size + _POST_ROW_BYTES for file in files)
            + len((client_id or "").encode())
            + sum(_POST_ROW_BYTES + len(named.name.encode()) for named in mentions)
        )
        limit = settings.ROOM_MAX_STORAGE_BYTES_PER_ORGANIZATION
        if not await room_repo.reserve_post(self.db, room, size=size, limit=limit):
            raise BadRequestError(
                message="Room message storage limit reached. Contact your administrator.",
                details={"max_bytes": limit},
            )

    async def _posted(self, message: Message, author_id: UUID) -> MessageRead:
        from app.services.conversation import ConversationService

        author = await user_repo.get_by_id(self.db, author_id)
        read = MessageRead.model_validate(message)
        read.sender = ChatPerson.of(author) if author is not None else None
        read.reply_to = await ConversationService(self.db).reply_quoted(message)
        return read

    async def leave_organization(self, organization_id: UUID, user_id: UUID) -> None:
        """Take somebody the organization lets go out of every room in it.

        Called by `end_membership`, so it holds for removal, leaving, a directory
        sync and a lost role alike. Each room is left as `leave` leaves it, so
        none keeps an owner nobody can act as any more.
        """
        rooms = await conversation_member_repo.in_organization(
            self.db, organization_id=organization_id, user_id=user_id
        )
        for member, room in rooms:
            await self._step_out(room, member)

    async def leave_everywhere(self, user_id: UUID) -> None:
        """Take somebody whose account is being deleted out of every room they are in.

        Their memberships would go by cascade with the account, which no leaving
        sees, and a room they owned would keep no owner. Each is left as `leave`
        leaves it instead, in every organization at once.
        """
        for member, room in await conversation_member_repo.of_user(self.db, user_id=user_id):
            await self._step_out(room, member)

    async def _remove(self, member: ConversationMember) -> None:
        await conversation_member_repo.remove(self.db, member)
        spawn_after_commit(
            self.db,
            chat_room.member_left(str(member.conversation_id), member.user_id),
            name="room-departure",
        )

    async def _step_out(self, room: Conversation, member: ConversationMember) -> None:
        # Two departures at once each read their role before the other wrote: the
        # owner's would promote the person whose own departure then deletes them
        # as a plain member. Under the room's lock the role is read again.
        await room_repo.lock(self.db, room.id, organization_id=room.organization_id)
        current = await conversation_member_repo.current(
            self.db, conversation_id=room.id, user_id=member.user_id
        )
        if current is None:
            return
        await self._remove(current)
        self._announce(room)
        if room.direct_key is None:
            await self._note(room, [member.user_id], "left")
        if current.role != OWNER and room.direct_key is None:
            return
        heir = await conversation_member_repo.longest_present(self.db, conversation_id=room.id)
        if heir is not None and room.direct_key is not None:
            # Nobody owns a conversation between two; the one left keeps reading it.
            return
        if heir is not None:
            await conversation_member_repo.set_role(self.db, heir, role=OWNER)
        elif not room.is_global:
            # No owner can rename an empty room. Keep its history closed and
            # release its public name without modifying any messages.
            await room_repo.update(
                self.db, room, values={"is_archived": True, "visibility": "private"}
            )

    async def is_room(self, organization_id: UUID, conversation_id: UUID) -> bool:
        """Whether this organization's conversation is a room.

        Asked before a turn is written, because in a room only an agent named with
        `@` answers. Who may add the turn is the write's own question.
        """
        conversation = await conversation_repo.get_conversation_by_id(self.db, conversation_id)
        return (
            conversation is not None
            and conversation.organization_id == organization_id
            and conversation.kind == "room"
        )

    async def has_member(self, organization_id: UUID, conversation_id: UUID, user_id: UUID) -> bool:
        """Whether `conversation_id` is this organization's room and `user_id` is in it.

        A room's members read everything said in it, an agent's waiting calls
        included (#3902). Archived or not: a member reads their archived room.
        """
        if not await organization_repo.rooms_enabled(
            self.db, organization_id
        ) or not await self.is_room(organization_id, conversation_id):
            return False
        member = await conversation_member_repo.get(
            self.db, conversation_id=conversation_id, user_id=user_id
        )
        return member is not None

    async def thread_agent(
        self, organization_id: UUID, conversation_id: UUID, reply_to: UUID
    ) -> UUID | None:
        """The agent whose thread a reply to `reply_to` lands in, if it is one's.

        A thread under an agent's message, or under a question to an agent, is
        that agent's: a reply in it is a question to it, answered without being
        named (#3902). Any other thread a person started is theirs, even where an
        agent has answered in it. `None` for a message outside this organization's
        room, as for a person's thread.
        """
        if not await self.is_room(organization_id, conversation_id):
            return None
        answered = await conversation_repo.get_message_by_id(self.db, reply_to)
        if answered is None or answered.conversation_id != conversation_id:
            return None
        root = thread_root(answered)
        first = (
            answered
            if root == answered.id
            else await conversation_repo.get_message_by_id(self.db, root)
        )
        if first is None:
            return None
        if first.role == "assistant":
            return first.agent_id
        return next(
            (
                UUID(str(part["mention_id"]))
                for part in first.parts or []
                if part.get("type") == "mention" and part.get("mention_kind") == "participant"
            ),
            None,
        )

    async def entered(
        self, ctx: AuthContext, room_id: UUID, *, writing: bool = False
    ) -> Conversation:
        """The room, for one of its members and nobody else.

        `writing` also refuses an archived room, whose members only read it, and
        charges the change to the member's and the organization's budget. It holds
        the room until the transaction ends, so nobody writes past a removal or an
        archive that committed first, and changes to one room do not cross.

        Raises:
            NotFoundError: No such room, or this person is not in it.
            BadRequestError: They mean to change a room that is archived.
            RateLimitError: Too many changes by the member or the organization.
        """
        if writing:
            await room_repo.lock(self.db, room_id, organization_id=ctx.organization_id)
        room, member = await self._visible(ctx, room_id)
        if member is None:
            raise _missing(room_id)
        if writing:
            if room.is_archived:
                raise BadRequestError(message="This room is archived", details={"room_id": room.id})
            await rate_limit.require_write_budget(
                surface="room_activity",
                organization_id=ctx.organization_id,
                user_id=ctx.subject_id,
                member_limit=rate_limit.Limit(attempts=60),
                organization_limit=rate_limit.Limit(attempts=600),
            )
        return room

    async def _room(self, ctx: AuthContext, room_id: UUID) -> Conversation:
        if not await organization_repo.rooms_enabled(self.db, ctx.organization_id):
            raise _missing(room_id)
        room = await room_repo.get(self.db, organization_id=ctx.organization_id, room_id=room_id)
        if room is None:
            raise _missing(room_id)
        return room

    async def _visible(
        self, ctx: AuthContext, room_id: UUID
    ) -> tuple[Conversation, ConversationMember | None]:
        """The room and the caller's place in it, if they may see it at all.

        A member sees their room, archived or not. Anybody else sees it only
        while it is open and not archived, which is when they may join it.
        """
        room = await self._room(ctx, room_id)
        member = await conversation_member_repo.current(
            self.db, conversation_id=room.id, user_id=ctx.subject_id
        )
        if member is None and (room.visibility != "open" or room.is_archived):
            raise _missing(room_id)
        return room, member

    async def _require_colleagues(
        self, ctx: AuthContext, user_ids: list[UUID], *, field: str
    ) -> None:
        await user_repo.hold_key_share(self.db, user_ids)
        colleagues = await member_repo.list_member_ids_for(
            self.db, organization_id=ctx.organization_id, user_ids=user_ids, hold_membership=True
        )
        strangers = [user_id for user_id in user_ids if user_id not in colleagues]
        if strangers:
            raise refused_field(
                field, "Only people in this organization can be in its rooms", user_ids=strangers
            )

    async def _require_free_name(
        self, organization_id: UUID, name: str, *, excluding: UUID | None = None
    ) -> None:
        if await room_repo.name_taken(
            self.db, organization_id=organization_id, name=name, excluding=excluding
        ):
            raise _name_taken(name)

    async def _members(self, room: Conversation) -> RoomMemberList:
        rows = await conversation_member_repo.list_with_people(self.db, conversation_id=room.id)
        items = [
            RoomMemberRead.model_validate(
                {"person": ChatPerson.of(user), "role": member.role, "joined_at": member.joined_at}
            )
            for member, user in rows
        ]
        return RoomMemberList(items=items, total=len(items))

    async def _read(self, ctx: AuthContext, room: Conversation) -> RoomRead:
        return (await self._read_many(ctx, [room]))[0]

    async def _read_many(self, ctx: AuthContext, rooms: list[Conversation]) -> list[RoomRead]:
        ids = [room.id for room in rooms]
        counts = await conversation_member_repo.counts(self.db, conversation_ids=ids)
        roles = await conversation_member_repo.roles_of(
            self.db, user_id=ctx.subject_id, conversation_ids=ids
        )
        others = await room_repo.others_in_direct(
            self.db, room_ids=list(roles), user_id=ctx.subject_id
        )
        read_at = await conversation_repo.read_times(
            self.db, user_id=ctx.subject_id, conversation_ids=list(roles)
        )
        news = await room_repo.news(self.db, user_id=ctx.subject_id, room_ids=list(roles))
        muted = await conversation_member_repo.muted_in(
            self.db, user_id=ctx.subject_id, conversation_ids=list(roles)
        )
        in_call = await chat_room.in_calls([str(room_id) for room_id in roles])
        # Validated rather than constructed: the columns are plain strings, and
        # the CHECKs that keep them to the schema's literals are the database's.
        return [
            RoomRead.model_validate(
                {
                    "id": room.id,
                    # Each of the two sees the other's name, as it is now.
                    "name": ChatPerson.of(others[room.id]).name
                    if room.id in others
                    else room.title,
                    "description": room.description,
                    "visibility": room.visibility,
                    "is_archived": room.is_archived,
                    "is_global": room.is_global,
                    "member_count": counts.get(room.id, 0),
                    "my_role": roles.get(room.id),
                    "unread_count": news.get(room.id, (0, False))[0],
                    # Everything written directly to somebody is for them.
                    "mentioned": news.get(room.id, (0, False))[1]
                    or (room.id in others and room.id in news),
                    "direct": ChatPerson.of(others[room.id]) if room.id in others else None,
                    "last_read_at": read_at.get(room.id),
                    "muted": room.id in muted,
                    "call_count": in_call.get(str(room.id), 0),
                    "created_at": room.created_at,
                    "updated_at": room.updated_at,
                }
            )
            for room in rooms
        ]


def _require_owner(member: ConversationMember | None, room: Conversation) -> None:
    if member is None or member.role != OWNER:
        raise AuthorizationError(
            message="Only the room's owners can do this", details={"room_id": room.id}
        )


def _missing(room_id: UUID) -> NotFoundError:
    return NotFoundError(message="Room not found", details={"room_id": room_id})


def _name_taken(name: str) -> AlreadyExistsError:
    return AlreadyExistsError(
        message="A room with this name already exists", details={"name": name}
    )


def thread_root(answered: Message) -> UUID:
    """The thread a reply to `answered` belongs to in a room: its first message.

    A room's thread is one level deep (#3902), so a reply to a reply joins the
    thread the answered message is in rather than opening one under it.
    """
    return answered.reply_to_message_id or answered.id


def quoted_reply(answered: Message) -> UUID | None:
    """The reply an answer to `answered` quotes; answering the thread's head quotes nothing."""
    return None if answered.reply_to_message_id is None else answered.id
