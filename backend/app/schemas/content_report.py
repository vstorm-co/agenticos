"""Reports of objectionable messages, member blocks, and consent to AI processing."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.db.models.content_report import MAX_REPORT_NOTE_LENGTH
from app.schemas.base import BaseSchema
from app.schemas.conversation import ChatPerson, ConversationAgent

Reason = Literal["offensive", "harassment", "harmful", "spam", "other"]
Status = Literal["open", "dismissed", "content_removed"]


class ContentReportCreate(BaseSchema):
    reason: Reason
    note: str | None = Field(
        default=None,
        max_length=MAX_REPORT_NOTE_LENGTH,
        description="What the reporter adds for whoever decides the report",
    )
    block_author: bool = Field(
        default=False,
        description=(
            "Also block the member who wrote the message: their messages are hidden from "
            "you. Refused for an agent's answer, which has no member to block."
        ),
    )


class ContentReportFiled(BaseSchema):
    """What the reporter is told: the report was filed, and whether the author is blocked."""

    id: UUID
    blocked_author: bool


class ContentReportRead(BaseSchema):
    """A report as the people who decide it read it."""

    id: UUID
    reason: Reason
    note: str | None
    status: Status
    message_role: Literal["user", "assistant"]
    excerpt: str = Field(description="The start of the message, kept when it is removed")
    message_id: UUID | None = Field(description="Null once the message is removed")
    conversation_id: UUID | None
    reporter: ChatPerson
    reported_user: ChatPerson | None = Field(
        default=None,
        description="Who wrote it; null for an agent's answer or an account since deleted",
    )
    agent: ConversationAgent | None = Field(
        default=None, description="The agent that wrote it, while it exists"
    )
    blocked_author: bool
    resolved_by_user_id: UUID | None = None
    resolved_at: datetime | None = None
    created_at: datetime


class ContentReportList(BaseSchema):
    items: list[ContentReportRead]
    total: int


class MemberBlockRead(ChatPerson):
    email: str
    blocked_at: datetime


class MemberBlockList(BaseSchema):
    items: list[MemberBlockRead]


class AiProvider(BaseSchema):
    name: str = Field(description="The provider, as the console names it")
    models: list[str] = Field(description="The organization's models it serves")


class AiProcessingRead(BaseSchema):
    """Where this person's messages go, and whether they agreed to it in the phone app."""

    consented_at: datetime | None
    providers: list[AiProvider]
