"""What a room keeps beside its messages: pins, decisions, polls, tasks and plans."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from app.schemas.base import BaseSchema
from app.schemas.conversation import ChatPerson, ChatReader
from app.schemas.room import ROOM_MESSAGE_MAX
from app.schemas.task import TaskStatus

RoomMarkKind = Literal["pin", "decision"]

MARK_TEXT_MAX = 500
POLL_OPTIONS_MAX = 10
CALL_NOTES_MAX = 4000
SCHEDULED_MENTIONS_MAX = 20

PollQuestion = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)
]
PollOption = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class RoomMessageRef(BaseSchema):
    """A message in the room, as much of it as a list pointing at it needs."""

    message_id: UUID
    thread_id: UUID | None = Field(
        default=None, description="The message heading the thread it is in; null on the main line"
    )
    author: ChatPerson | None = None
    agent_id: UUID | None = Field(default=None, description="The agent that wrote it, if one did")
    written_at: datetime


class RoomMarkSet(BaseSchema):
    """What was agreed, for a decision. A pin quotes the message and needs none."""

    text: str | None = Field(default=None, max_length=MARK_TEXT_MAX)


class RoomDecisionCreate(BaseSchema):
    """What was agreed, said in the room and kept at once."""

    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MARK_TEXT_MAX)
    ]


class RoomMarkRead(RoomMessageRef):
    kind: RoomMarkKind
    text: str
    marked_by: ChatPerson | None = None
    marked_at: datetime


class RoomPollCreate(BaseSchema):
    """A question to the room and the answers to choose from."""

    question: PollQuestion
    options: list[PollOption] = Field(min_length=2, max_length=POLL_OPTIONS_MAX)
    multiple: bool = Field(default=False, description="Whether one person may choose several")

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if len({option.casefold() for option in self.options}) != len(self.options):
            raise ValueError("Each answer can appear only once")
        return self


class RoomPollVoteSet(BaseSchema):
    """Which answers the voter stands behind now. None takes their vote back."""

    choices: list[int] = Field(max_length=POLL_OPTIONS_MAX)


class RoomPollOption(BaseSchema):
    text: str
    voters: list[ChatPerson]


class RoomPollRead(BaseSchema):
    message_id: UUID
    question: str
    options: list[RoomPollOption]
    multiple: bool
    closed: bool
    my_choices: list[int]
    can_close: bool


class RoomTaskCreate(BaseSchema):
    """A message handed to somebody: a person in the room, or an agent."""

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    assignee_user_id: UUID | None = None
    assignee_agent_id: UUID | None = None
    due_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def one_assignee(self) -> Self:
        if (self.assignee_user_id is None) == (self.assignee_agent_id is None):
            raise ValueError("Give the task to one person or one agent")
        return self


class RoomTaskStatusSet(BaseSchema):
    status: TaskStatus


class RoomTaskRead(BaseSchema):
    """Where the work made from a message stands."""

    task_id: UUID
    message_id: UUID
    title: str
    status: TaskStatus
    assignee: ChatPerson | None = None
    agent_id: UUID | None = None
    due_at: datetime | None = None
    table_id: UUID


class RoomScheduledPostCreate(BaseSchema):
    """A message to send later, in its author's name."""

    content: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=ROOM_MESSAGE_MAX)
    ]
    mentioned_ids: list[UUID] = Field(default_factory=list, max_length=SCHEDULED_MENTIONS_MAX)
    send_at: AwareDatetime


class RoomScheduledPostRead(BaseSchema):
    id: UUID
    content: str
    send_at: datetime
    refusal: str | None = Field(
        default=None, description="Why it could not be sent when its time came"
    )


class RoomCallRead(BaseSchema):
    """The voice call going on in the room."""

    id: UUID
    started_at: datetime
    people: list[ChatPerson]
    notes: str = Field(default="", description="What the people in it have written down so far")


class RoomCallHeld(BaseSchema):
    """A call as the message about it shows it, going on or over."""

    id: UUID
    message_id: UUID
    started_at: datetime
    minutes: int | None = Field(
        default=None, description="How long it lasted; null while it goes on or where unknown"
    )
    people: list[ChatPerson] = Field(description="Everybody who took part, in the order they came")
    notes: str = ""


class RoomMessagesRemoved(BaseSchema):
    """Every message that went with the one removed: an agent's answer can be several."""

    message_ids: list[UUID]


class RoomCallNotes(BaseSchema):
    notes: str = Field(max_length=CALL_NOTES_MAX)
    written_over: str | None = Field(
        default=None,
        max_length=CALL_NOTES_MAX,
        description="The notes as they were when this edit began. If somebody else has "
        "changed them since, this edit's new lines are added to theirs.",
    )
    call_id: UUID = Field(
        description="The call they are about. Refused once that call has ended, so a late "
        "save never lands in the next one.",
    )


class IceServer(BaseSchema):
    """A server that helps two browsers reach each other, in the browser's own terms."""

    urls: list[str]
    username: str | None = None
    credential: str | None = None


class RoomActivity(BaseSchema):
    """Everything a room keeps beside its messages, as this reader sees it."""

    pins: list[RoomMarkRead]
    decisions: list[RoomMarkRead]
    polls: list[RoomPollRead]
    tasks: list[RoomTaskRead]
    can_edit_tasks: bool = Field(description="Whether this reader may hand out and move tasks")
    scheduled: list[RoomScheduledPostRead] = Field(description="The reader's own, soonest first")
    call: RoomCallRead | None = None
    calls: list[RoomCallHeld] = Field(
        default_factory=list, description="The calls the room's messages tell of, newest first"
    )
    readers: list[ChatReader] = Field(
        default_factory=list,
        description="The other members who have opened the room, whoever read it last first",
    )


class RoomSearchHit(RoomMessageRef):
    excerpt: str
    files: list[str] = Field(default_factory=list, description="Names of its matching files")


class RoomSearchResults(BaseSchema):
    items: list[RoomSearchHit]
    has_more: bool


class RoomCatchUp(BaseSchema):
    """What happened in a room while the reader was away. Read from rows; no model writes it."""

    since: datetime
    message_count: int
    people: list[ChatPerson]
    agent_ids: list[UUID]
    decisions: list[RoomMarkRead]
    for_you: list[RoomSearchHit] = Field(description="Messages naming the reader, oldest first")
    files: list[RoomSearchHit]
    polls: list[RoomPollRead] = Field(description="Open polls the reader has not answered")
    tasks: list[RoomTaskRead] = Field(description="Open tasks in the room given to the reader")
