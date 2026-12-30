"""Pins, decisions, polls, search and what a member missed, in one room (#3902).

Everything here is the room's members' alone, by the same membership that lets
them read its messages, and shows a reader nothing they hid or somebody withdrew.
A change is announced to the room without its contents; each open tab reads the
activity again as its own person.
"""

from collections.abc import Collection, Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_after_commit
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.field_errors import refused_field
from app.core.permissions import AuthContext
from app.db.models.conversation import Message
from app.db.models.room_activity import RoomMark, RoomPoll
from app.db.models.user import User
from app.repositories import conversation_member_repo, conversation_repo, room_activity_repo
from app.repositories.room_activity import Found
from app.schemas.conversation import ChatPerson, ChatReader
from app.schemas.room import RoomMessagePost
from app.schemas.room_activity import (
    MARK_TEXT_MAX,
    RoomActivity,
    RoomCatchUp,
    RoomDecisionCreate,
    RoomMarkKind,
    RoomMarkRead,
    RoomMarkSet,
    RoomPollCreate,
    RoomPollOption,
    RoomPollRead,
    RoomSearchHit,
    RoomSearchResults,
    RoomTaskRead,
)
from app.services import chat_room, rate_limit
from app.services.room import OWNER, RoomService
from app.services.task_access import may_edit_board_table
from app.services.task_columns import from_cells

EXCERPT_LENGTH = 200
MARKS_MAX = 200
"""The most pins, and the most decisions, one room keeps. Past it a list is not read."""
SEARCH_TERMS_MAX = 8
SEARCH_PAGE = 30
CAUGHT_UP_ITEMS = 20

_OPEN = {"planned", "in_progress", "waiting_for_user", "blocked"}


class RoomActivityService:
    """What a room keeps beside its messages, and finding a way back into them."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.rooms = RoomService(db)

    async def read(self, ctx: AuthContext, room_id: UUID) -> RoomActivity:
        """Everything beside the room's messages, as this member sees it.

        Raises:
            NotFoundError: No such room, or this person is not in it.
        """
        from app.services.room_call import RoomCallService
        from app.services.room_schedule import RoomScheduleService

        await self.rooms.entered(ctx, room_id)
        calls = RoomCallService(self.db)
        return RoomActivity(
            pins=await self._marks(ctx, room_id, kind="pin"),
            decisions=await self._marks(ctx, room_id, kind="decision"),
            polls=await self._polls(ctx, room_id),
            tasks=await self._tasks(ctx, room_id),
            can_edit_tasks=await may_edit_board_table(self.db, ctx, "room", room_id),
            scheduled=await RoomScheduleService(self.db).waiting(ctx, room_id),
            call=await calls.live(room_id),
            calls=await calls.held(ctx, room_id),
            readers=[
                ChatReader(**ChatPerson.of(user).model_dump(), read_at=read_at)
                for user, read_at in await room_activity_repo.readers(
                    self.db, room_id=room_id, besides=ctx.subject_id
                )
            ],
        )

    async def mark(
        self,
        ctx: AuthContext,
        room_id: UUID,
        message_id: UUID,
        kind: RoomMarkKind,
        data: RoomMarkSet,
    ) -> RoomActivity:
        """Pin a message, or keep it as a decision in the member's own words.

        Marking a message again replaces a decision's words and keeps who made it.

        Raises:
            NotFoundError: The room or the message is not this person's to read.
            BadRequestError: The room is archived or keeps too many already.
        """
        await self.rooms.entered(ctx, room_id, writing=True)
        message = await self._message(ctx, room_id, message_id)
        said = (data.text or "").strip()
        kept = await room_activity_repo.is_marked(self.db, message_id=message.id, kind=kind)
        if (
            not kept
            and await room_activity_repo.mark_count(self.db, room_id=room_id, kind=kind)
            >= MARKS_MAX
        ):
            raise BadRequestError(message="This room keeps too many of these. Remove some first.")
        await room_activity_repo.set_mark(
            self.db,
            message=message,
            kind=kind,
            text=said or _opening(message.content, MARK_TEXT_MAX),
            marked_by=ctx.subject_id,
        )
        return await self._changed(ctx, room_id)

    async def unmark(
        self, ctx: AuthContext, room_id: UUID, message_id: UUID, kind: RoomMarkKind
    ) -> RoomActivity:
        """Take a pin or a decision back. Any member may, as any member may set one."""
        await self.rooms.entered(ctx, room_id, writing=True)
        await room_activity_repo.clear_mark(
            self.db, room_id=room_id, message_id=message_id, kind=kind
        )
        return await self._changed(ctx, room_id)

    async def start_poll(
        self, ctx: AuthContext, room_id: UUID, data: RoomPollCreate
    ) -> RoomActivity:
        """Ask the room a question with answers to choose from, as a message of the asker's.

        The answers are in the message's own words too, so the room's search, an
        agent reading the room and an export all hold them.
        """
        listed = "\n".join(f"- {option}" for option in data.options)
        message_id = await self.say(ctx, room_id, f"{data.question}\n\n{listed}")
        await self.attach_poll(message_id, data, asked_by=ctx.subject_id)
        return await self._changed(ctx, room_id)

    async def decide(
        self, ctx: AuthContext, room_id: UUID, data: RoomDecisionCreate
    ) -> RoomActivity:
        """Say in the room what was agreed, and keep it as a decision.

        Raises:
            NotFoundError: No such room, or this person is not in it.
            BadRequestError: The room is archived or keeps too many already.
        """
        message_id = await self.say(ctx, room_id, data.text)
        return await self.mark(ctx, room_id, message_id, "decision", RoomMarkSet(text=data.text))

    async def say(self, ctx: AuthContext, room_id: UUID, content: str) -> UUID:
        """Post a message of the member's for what is about to hang on it.

        Raises:
            NotFoundError: No such room, or this person is not in it.
            BadRequestError: The room is archived or has reached its storage limit.
        """
        await self.rooms.entered(ctx, room_id, writing=True)
        posted, _ = await self.rooms.post_message(ctx, room_id, RoomMessagePost(content=content))
        spawn_after_commit(
            self.db,
            chat_room.message(str(room_id), posted.model_dump(mode="json"), socket=""),
            name="room-activity-message",
        )
        return posted.id

    async def attach_poll(
        self, message_id: UUID, data: RoomPollCreate, *, asked_by: UUID | None
    ) -> None:
        """Hang a poll on a message already in a room: a member's, or an agent's answer.

        `asked_by` may close it: its author, or whoever had the agent ask it.
        """
        message = await conversation_repo.get_message_by_id(self.db, message_id)
        if message is None:
            raise NotFoundError(message="Message not found in this room")
        await room_activity_repo.add_poll(
            self.db,
            message=message,
            question=data.question,
            options=list(data.options),
            multiple=data.multiple,
            asked_by=asked_by,
        )
        self.announce(message.conversation_id)

    async def vote(
        self, ctx: AuthContext, room_id: UUID, message_id: UUID, choices: Collection[int]
    ) -> RoomActivity:
        """Say which answers this member stands behind, in place of what they said before.

        Raises:
            NotFoundError: The room or the poll is not this person's to read.
            BadRequestError: The poll is closed, or the choice is not one it offers.
        """
        await self.rooms.entered(ctx, room_id, writing=True)
        poll, _ = await self._poll(ctx, room_id, message_id)
        chosen = set(choices)
        if poll.closed_at is not None:
            raise BadRequestError(message="This poll is closed")
        if not chosen <= set(range(len(poll.options))):
            raise refused_field("choices", "Choose from the answers the poll offers")
        if len(chosen) > 1 and not poll.multiple:
            raise refused_field("choices", "This poll takes one answer")
        await room_activity_repo.set_votes(
            self.db, message_id=message_id, user_id=ctx.subject_id, choices=chosen
        )
        return await self._changed(ctx, room_id)

    async def close_poll(self, ctx: AuthContext, room_id: UUID, message_id: UUID) -> RoomActivity:
        """End a poll. Whoever asked it may, and so may the room's owners.

        Raises:
            NotFoundError: The room or the poll is not this person's to read.
            AuthorizationError: They did not ask it and do not own the room.
        """
        await self.rooms.entered(ctx, room_id, writing=True)
        poll, _ = await self._poll(ctx, room_id, message_id)
        if not _may_close(ctx, poll, owns=await self._owns(ctx, room_id)):
            raise AuthorizationError(message="Only who asked it or the room's owners can close it")
        if poll.closed_at is None:
            await room_activity_repo.close_poll(self.db, poll)
        return await self._changed(ctx, room_id)

    async def search(
        self, ctx: AuthContext, room_id: UUID, query: str, *, skip: int = 0
    ) -> RoomSearchResults:
        """The room's messages and files holding every word of `query`, newest first."""
        await self.rooms.entered(ctx, room_id)
        terms = query.split()[:SEARCH_TERMS_MAX]
        if not terms:
            return RoomSearchResults(items=[], has_more=False)
        # Parts of words match, so each search reads the room's messages through.
        await rate_limit.require_write_budget(
            surface="room_search",
            organization_id=ctx.organization_id,
            user_id=ctx.subject_id,
            member_limit=rate_limit.Limit(attempts=60),
            organization_limit=rate_limit.Limit(attempts=600),
        )
        found = await room_activity_repo.search(
            self.db,
            room_id=room_id,
            reader_id=ctx.subject_id,
            terms=terms,
            skip=skip,
            limit=SEARCH_PAGE + 1,
        )
        return RoomSearchResults(
            items=await self._hits(found[:SEARCH_PAGE], around=terms[0]),
            has_more=len(found) > SEARCH_PAGE,
        )

    async def catch_up(self, ctx: AuthContext, room_id: UUID, since: datetime) -> RoomCatchUp:
        """What this member missed since `since`: decided, asked of them, attached.

        Counted and quoted from the room's rows. No model reads them, so it costs
        nothing, invents nothing and is there the moment the room opens.
        """
        await self.rooms.entered(ctx, room_id)
        reader = ctx.subject_id
        news = await room_activity_repo.since_then(
            self.db, room_id=room_id, reader_id=reader, since=since
        )
        naming = await room_activity_repo.naming(
            self.db, room_id=room_id, reader_id=reader, since=since, limit=CAUGHT_UP_ITEMS
        )
        attached = await room_activity_repo.with_files(
            self.db, room_id=room_id, reader_id=reader, since=since, limit=CAUGHT_UP_ITEMS
        )
        people = await conversation_repo.users_by_id(self.db, news.author_ids)
        return RoomCatchUp(
            since=since,
            message_count=news.message_count,
            people=[ChatPerson.of(people[one]) for one in news.author_ids if one in people],
            agent_ids=news.agent_ids,
            decisions=await self._marks(ctx, room_id, kind="decision", since=since),
            for_you=await self._hits(naming),
            files=await self._hits(attached),
            polls=[
                poll
                for poll in await self._polls(ctx, room_id)
                if not poll.closed and not poll.my_choices
            ],
            tasks=[
                task
                for task in await self._tasks(ctx, room_id)
                if task.status in _OPEN
                and task.assignee is not None
                and task.assignee.user_id == reader
            ],
        )

    def announce(self, room_id: UUID) -> None:
        spawn_after_commit(self.db, chat_room.activity(str(room_id)), name="room-activity")

    async def _changed(self, ctx: AuthContext, room_id: UUID) -> RoomActivity:
        self.announce(room_id)
        return await self.read(ctx, room_id)

    async def _message(self, ctx: AuthContext, room_id: UUID, message_id: UUID) -> Message:
        message = await room_activity_repo.shown_message(
            self.db, room_id=room_id, message_id=message_id, reader_id=ctx.subject_id
        )
        if message is None:
            raise NotFoundError(message="Message not found in this room")
        return message

    async def _poll(
        self, ctx: AuthContext, room_id: UUID, message_id: UUID
    ) -> tuple[RoomPoll, Message]:
        found = await room_activity_repo.lock_poll(
            self.db, room_id=room_id, message_id=message_id, reader_id=ctx.subject_id
        )
        if found is None:
            raise NotFoundError(message="Poll not found in this room")
        return found

    async def _owns(self, ctx: AuthContext, room_id: UUID) -> bool:
        member = await conversation_member_repo.current(
            self.db, conversation_id=room_id, user_id=ctx.subject_id
        )
        return member is not None and member.role == OWNER

    async def _marks(
        self, ctx: AuthContext, room_id: UUID, *, kind: RoomMarkKind, since: datetime | None = None
    ) -> list[RoomMarkRead]:
        rows = await room_activity_repo.marks(
            self.db, room_id=room_id, reader_id=ctx.subject_id, kind=kind, since=since
        )
        people = await self._people([mark.marked_by for mark, _ in rows], (m for _, m in rows))
        return [_mark_read(mark, message, people) for mark, message in rows]

    async def _polls(self, ctx: AuthContext, room_id: UUID) -> list[RoomPollRead]:
        rows = await room_activity_repo.polls(self.db, room_id=room_id, reader_id=ctx.subject_id)
        if not rows:
            return []
        owns = await self._owns(ctx, room_id)
        voters: dict[tuple[UUID, int], list[ChatPerson]] = {}
        mine: dict[UUID, list[int]] = {}
        for vote, user in await room_activity_repo.votes(
            self.db, [poll.message_id for poll, _ in rows]
        ):
            voters.setdefault((vote.message_id, vote.choice), []).append(ChatPerson.of(user))
            if vote.user_id == ctx.subject_id:
                mine.setdefault(vote.message_id, []).append(vote.choice)
        return [
            RoomPollRead(
                message_id=poll.message_id,
                question=poll.question,
                options=[
                    RoomPollOption(text=text, voters=voters.get((poll.message_id, index), []))
                    for index, text in enumerate(poll.options)
                ],
                multiple=poll.multiple,
                closed=poll.closed_at is not None,
                my_choices=sorted(mine.get(poll.message_id, [])),
                can_close=_may_close(ctx, poll, owns=owns),
            )
            for poll, _ in rows
        ]

    async def _tasks(self, ctx: AuthContext, room_id: UUID) -> list[RoomTaskRead]:
        rows = [
            (message_id, record, from_cells(board, record.values))
            for message_id, record, board in await room_activity_repo.tasks(
                self.db, room_id=room_id, organization_id=ctx.organization_id
            )
        ]
        people = await self._people([fields.assignee_user_id for _, _, fields in rows])
        return [
            RoomTaskRead(
                task_id=record.id,
                message_id=message_id,
                title=fields.title,
                status=fields.status,
                assignee=_person(people, fields.assignee_user_id),
                agent_id=fields.assignee_agent_id,
                due_at=fields.due_at,
                table_id=record.table_id,
            )
            for message_id, record, fields in rows
        ]

    async def _hits(self, found: list[Found], *, around: str = "") -> list[RoomSearchHit]:
        people = await self._people([], (one.message for one in found))
        return [
            RoomSearchHit(
                message_id=one.message.id,
                thread_id=one.message.reply_to_message_id,
                author=_author(one.message, people),
                agent_id=one.message.agent_id,
                written_at=one.message.created_at,
                excerpt=_opening(one.message.content, EXCERPT_LENGTH, around=around),
                files=one.files,
            )
            for one in found
        ]

    async def _people(
        self, ids: Iterable[UUID | None], messages: Iterable[Message] = ()
    ) -> dict[UUID, User]:
        wanted = {*ids, *(message.author_user_id for message in messages)}
        return await conversation_repo.users_by_id(
            self.db, {one for one in wanted if one is not None}
        )


def _person(people: dict[UUID, User], user_id: UUID | None) -> ChatPerson | None:
    user = people.get(user_id) if user_id is not None else None
    return ChatPerson.of(user) if user is not None else None


def _author(message: Message, people: dict[UUID, User]) -> ChatPerson | None:
    return _person(people, message.author_user_id) if message.role == "user" else None


def _mark_read(mark: RoomMark, message: Message, people: dict[UUID, User]) -> RoomMarkRead:
    return RoomMarkRead.model_validate(
        {
            "message_id": message.id,
            "thread_id": message.reply_to_message_id,
            "author": _author(message, people),
            "agent_id": message.agent_id,
            "written_at": message.created_at,
            "kind": mark.kind,
            "text": mark.text,
            "marked_by": _person(people, mark.marked_by),
            "marked_at": mark.created_at,
        }
    )


def _may_close(ctx: AuthContext, poll: RoomPoll, *, owns: bool) -> bool:
    return owns or poll.asked_by == ctx.subject_id


def _opening(content: str, length: int, *, around: str = "") -> str:
    """The message on one line, cut to `length` with `around` still in it."""
    line = " ".join(content.split())
    start = 0
    if around and len(line) > length:
        # Kept a little into the excerpt, so what leads up to the word is read too.
        start = max(
            0, min(line.casefold().find(around.casefold()) - length // 4, len(line) - length + 1)
        )
    cut = line[start : start + length]
    head = "…" if start else ""
    tail = "…" if start + length < len(line) else ""
    if not head and not tail:
        return cut
    return f"{head}{cut[: length - len(head) - len(tail)].strip()}{tail}"
