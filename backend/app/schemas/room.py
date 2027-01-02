"""Rooms: conversations people share by membership (#3902)."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.schemas.base import BaseSchema
from app.schemas.conversation import ChatPerson, QuotedExcerpt

RoomVisibility = Literal["open", "private"]
RoomRole = Literal["owner", "member"]

ROOM_NAME_MAX = 80
ROOM_DESCRIPTION_MAX = 500
ROOM_INVITE_MAX = 100
# Every member's screen draws a room's message as it arrives, so one the size of
# a document is refused rather than broadcast; a file is attached, not pasted.
ROOM_MESSAGE_MAX = 20_000


class RoomLink(BaseSchema):
    """Address of the page a member chose to preview."""

    url: str = Field(min_length=1, max_length=2048)


class RoomLinkPreview(BaseSchema):
    """Only plain text leaves the server. Images, scripts and markup stay remote."""

    title: str | None = None
    description: str | None = None


class RoomCreate(BaseSchema):
    """A new room, and the people put in it beside its creator."""

    name: str = Field(min_length=1, max_length=ROOM_NAME_MAX)
    description: str | None = Field(default=None, max_length=ROOM_DESCRIPTION_MAX)
    visibility: RoomVisibility = "open"
    member_ids: list[UUID] = Field(default_factory=list, max_length=ROOM_INVITE_MAX)


class RoomMessagePost(BaseSchema):
    """A person's message in a room, as the composer sends it.

    No role, agent or run: a room's message is its author's words, answered by
    nobody, and those fields are not the sender's to claim.
    """

    content: str = Field(max_length=ROOM_MESSAGE_MAX)
    file_ids: list[UUID] = Field(default_factory=list, max_length=20)
    client_message_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Submitting tab correlation id, so the tab recognises its own message",
    )
    reply_to_message_id: UUID | None = Field(
        default=None,
        description=(
            "The earlier message in this room the message answers. The message is"
            " written in that message's thread; a reply under an agent's answer,"
            " or under a question to an agent, is a question to that agent and is refused"
            " here"
        ),
    )
    quoted_excerpt: QuotedExcerpt | None = Field(
        default=None,
        description=(
            "The passage of the answered message this reply quotes, where the person "
            "selected one. Null quotes the start of that message, as before."
        ),
    )

    @model_validator(mode="after")
    def check_payload(self) -> Self:
        if not self.content and not self.file_ids:
            raise ValueError("A room message needs text or an attachment")
        if len(set(self.file_ids)) != len(self.file_ids):
            raise ValueError("Each attachment can appear only once")
        return self


class RoomUpdate(BaseSchema):
    """What a room's owner changes. `is_archived` an administrator may change too."""

    name: str | None = Field(default=None, min_length=1, max_length=ROOM_NAME_MAX)
    description: str | None = Field(default=None, max_length=ROOM_DESCRIPTION_MAX)
    visibility: RoomVisibility | None = None
    is_archived: bool | None = None


class RoomMembersAdd(BaseSchema):
    """People a room's owner puts in it. Each must be in the organization."""

    user_ids: list[UUID] = Field(min_length=1, max_length=ROOM_INVITE_MAX)


class RoomRead(BaseSchema):
    """A room as a person sees it in a list, whether or not they are in it.

    An open room is shown to everybody in the organization so they can find and
    join it; what it says is for its members, so `GET /conversations/{id}`
    refuses everyone else.
    """

    id: UUID
    name: str
    description: str | None = None
    visibility: RoomVisibility
    is_archived: bool
    member_count: int
    my_role: RoomRole | None = Field(
        default=None, description="The reader's role in the room; null when they are not in it"
    )
    unread_count: int = Field(
        default=0,
        description=(
            "Messages since the reader last opened the room, their own left out; "
            "always 0 for a room they are not in"
        ),
    )
    mentioned: bool = Field(
        default=False, description="Whether one of those unread messages names the reader"
    )
    is_global: bool = Field(
        default=False,
        description=(
            "Whether this is the organization's own room, which everybody is in and nobody "
            "leaves, closes or archives"
        ),
    )
    direct: ChatPerson | None = Field(
        default=None,
        description="The other person, where this is a conversation between two; null for a room",
    )
    last_read_at: datetime | None = Field(
        default=None, description="When the reader last opened it; null before the first time"
    )
    muted: bool = Field(
        default=False,
        description=(
            "Whether the reader's phone and browser stay quiet about the room's messages; "
            "one naming them is told either way"
        ),
    )
    call_count: int = Field(
        default=0, description="How many people are in the room's voice call now; 0 without one"
    )
    created_at: datetime
    updated_at: datetime | None = None


class RoomMute(BaseSchema):
    """Whether you hear of what is written in the room."""

    muted: bool


class RoomDirect(BaseSchema):
    """Whom to write to directly, and the first words where there are some."""

    user_id: UUID
    message: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=ROOM_MESSAGE_MAX)
        ]
        | None
    ) = Field(default=None, description="Sent in your name once the conversation is open")
    client_message_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="An id of the sender's, so a repeated request sends the message once",
    )


class RoomList(BaseSchema):
    items: list[RoomRead]
    total: int


class RoomMemberRead(BaseSchema):
    """One person in a room."""

    person: ChatPerson
    role: RoomRole
    joined_at: datetime


class RoomMemberList(BaseSchema):
    items: list[RoomMemberRead]
    total: int
