"""What a person can point at with `@` in the chat composer (#2189).

Everything but a `member` and a `participant` is something the agent can reach;
a `member` is a teammate the message is addressed to (#3746), which the agent is
not told about, and a `participant` is another agent the person brings into the
chat to answer.
"""

from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema

MentionKind = Literal[
    "mcp",
    "capability",
    "agent",
    "collection",
    "skill",
    "context",
    "conversation",
    "member",
    "participant",
]

MentionShare = Literal["view", "edit"]


class MentionRef(BaseSchema):
    """One mention as a chat frame carries it: what kind of thing, and which."""

    kind: MentionKind
    id: str = Field(
        min_length=1,
        max_length=100,
        description=(
            "The thing's id: a connection or agent id, `inline:<name>` for an inline "
            "specialist, a capability id, a collection, skill or context file id, a "
            "catalog key for a person's own MCP account, a conversation id, a member's "
            "user id, an agent id for a `participant`, or `platform`"
        ),
    )


class MentionRequest(MentionRef):
    """A mention as the composer sends it, with what the author settled before sending."""

    share: MentionShare | None = Field(
        default=None,
        description=(
            "For a `member` who cannot open the chat yet: share it with them at this "
            "permission before they are told. Only the chat's owner can, and only for a "
            "chat outside a project"
        ),
    )


class Mentionable(MentionRef):
    """Something the person may point the agent at, as the composer lists it."""

    name: str
    detail: str | None = Field(
        default=None,
        description="A short line under the name: the MCP tools' prefix, or what an agent does",
    )
    icon: str | None = Field(
        default=None,
        description=(
            "The catalog's mark for an MCP server; for a capability, the tool whose "
            "icon the console draws for it"
        ),
    )
    host: str | None = Field(
        default=None,
        description=(
            "An MCP server's host, which the console draws its brand logo from - the "
            "host alone, because a connection's address can carry a credential"
        ),
    )
    slug: str | None = Field(default=None, description="An agent's handle, for its face")
    has_avatar: bool = False
    avatar_color: int | None = None


class MentionableList(BaseSchema):
    items: list[Mentionable]
    total: int


class MentionAccessRequest(BaseSchema):
    """Who the composer is about to mention, in which chat."""

    conversation_id: UUID | None = Field(
        default=None, description="The chat the message goes to; none for one it starts"
    )
    project_id: UUID | None = Field(
        default=None, description="The project a new chat starts in, when it starts in one"
    )
    user_ids: list[UUID] = Field(min_length=1, max_length=10)


class MentionAccess(BaseSchema):
    """Whether one mentioned member can open the chat, and whether the caller can share it."""

    user_id: UUID
    can_open: bool
    can_share: bool = Field(
        description="The caller may share the chat with them: they own it and it is not a project's"
    )


class MentionAccessList(BaseSchema):
    items: list[MentionAccess]
