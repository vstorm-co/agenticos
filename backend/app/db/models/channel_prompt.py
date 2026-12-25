"""An approval or a question put to somebody in a chat, as buttons (#2064, #2067, #2068).

A run that parks on a channel - on a gated tool call, or on an `ask_user`
question its person has not answered - is offered there as a message with a
button per choice. A button press arrives later, on another request, carrying
nothing but this row's id and the choice: what was asked, of which run, and in
which chat lives here, so a press cannot be forged into deciding something it
was never offered for.

One row per approval, and one per question: an `ask_user_question` call asks one
to ten, each its own message, and the call is answered once every one of its
rows has been. And one per answer that ended with next steps (#2301): its
`choices` are the steps, and a press is the presser saying one of them.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin

APPROVAL = "approval"
QUESTION = "question"
FOLLOW_UP = "follow_up"


class ChannelPrompt(Base, TimestampMixin):
    __tablename__ = "channel_prompts"
    __table_args__ = (
        UniqueConstraint("id", "organization_id", "bot_id", name="uq_prompt_owner"),
        # A retention delete of the parent finds these rows through it.
        Index(
            "ix_channel_prompts_approval_id",
            "approval_id",
            postgresql_where=text("approval_id IS NOT NULL"),
        ),
        CheckConstraint(
            "(kind = 'approval' AND approval_id IS NOT NULL)"
            " OR (kind = 'question' AND tool_call_id IS NOT NULL AND question_index IS NOT NULL)"
            " OR (kind = 'follow_up' AND chat_type IS NOT NULL)",
            name="ck_channel_prompts_kind",
        ),
        # A question's call is answered once all its rows are: read by run and call.
        Index("ix_channel_prompts_run_call", "run_id", "tool_call_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    bot_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("channel_bots.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    platform_chat_id: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("tool_approvals.id", ondelete="CASCADE"), nullable=True
    )
    tool_call_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    question_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    choices: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    multi_select: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    """A question several of whose choices may be picked: presses toggle into
    `answer` and its Done button answers it."""
    allow_custom: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    """A question that takes an answer in the person's own words: their next
    message in the chat answers it, rather than starting a turn."""
    chat_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    """For next steps, the kind of chat a press is replayed into as a message -
    `private` or `group` - which the press itself does not say."""
    answer: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return f"<ChannelPrompt(id={self.id}, run={self.run_id}, kind={self.kind})>"


class FeishuCardReceipt(Base, TimestampMixin):
    """Only the last successfully submitted card can answer this prompt."""

    __tablename__ = "feishu_card_receipts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["prompt_id", "organization_id", "bot_id"],
            ["channel_prompts.id", "channel_prompts.organization_id", "channel_prompts.bot_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["bot_id", "organization_id"],
            ["channel_bots.id", "channel_bots.organization_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("bot_id", "message_id", name="uq_feishu_card_message"),
    )
    prompt_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[uuid.UUID]
    bot_id: Mapped[uuid.UUID]
    authorization_generation: Mapped[uuid.UUID]
    platform_chat_id: Mapped[str] = mapped_column(Text)
    message_id: Mapped[str] = mapped_column(String(64))

    def __repr__(self) -> str:
        return f"<FeishuCardReceipt(prompt_id={self.prompt_id})>"


class FeishuCardEvent(Base, TimestampMixin):
    """A click survives job retention; a worker consumes it with the decision."""

    __tablename__ = "feishu_card_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["prompt_id", "organization_id", "bot_id"],
            ["channel_prompts.id", "channel_prompts.organization_id", "channel_prompts.bot_id"],
            ondelete="CASCADE",
        ),
        Index("ix_feishu_events_prompt", "prompt_id"),
    )
    bot_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    organization_id: Mapped[uuid.UUID]
    prompt_id: Mapped[uuid.UUID]
    consumed: Mapped[bool] = mapped_column(server_default=false())

    def __repr__(self) -> str:
        return f"<FeishuCardEvent(prompt_id={self.prompt_id})>"
