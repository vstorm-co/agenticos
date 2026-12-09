"""Reports of objectionable content, and the members a member has blocked.

A member reports a message they can read - an agent's answer, or what a teammate
wrote in a chat they share - to the people who manage the organization's members.
Those people dismiss the report or remove the message. A report may also block the
message's author for the one who filed it: a block hides what that person writes
from the blocker, and is told to the same people a report is.

The report keeps an excerpt of the message, so the decision can still be read after
the message is removed or its conversation deleted.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin

MAX_REPORT_NOTE_LENGTH = 1000
REPORT_EXCERPT_LENGTH = 500


class ReportReason(StrEnum):
    OFFENSIVE = "offensive"
    HARASSMENT = "harassment"
    HARMFUL = "harmful"
    SPAM = "spam"
    OTHER = "other"


class ReportStatus(StrEnum):
    OPEN = "open"
    DISMISSED = "dismissed"
    CONTENT_REMOVED = "content_removed"


class ContentReport(Base, TimestampMixin):
    """One member's report of one message."""

    __tablename__ = "content_reports"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reporter_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        # Deleting an account finds the reports it filed through this column.
        index=True,
    )
    # `SET NULL`: removing the message is one way a report is settled.
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The member who wrote the message; none for an agent's answer.
    reported_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The agent that wrote it; none for a member's message.
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
    )
    message_role: Mapped[str] = mapped_column(String(16), nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The reporter blocked the author with this report.
    blocked_author: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=ReportStatus.OPEN.value,
        server_default=ReportStatus.OPEN.value,
    )
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "reason IN ('offensive', 'harassment', 'harmful', 'spam', 'other')",
            name="ck_content_report_reason",
        ),
        CheckConstraint(
            "status IN ('open', 'dismissed', 'content_removed')",
            name="ck_content_report_status",
        ),
        CheckConstraint("message_role IN ('user', 'assistant')", name="ck_content_report_role"),
        CheckConstraint(
            f"note IS NULL OR char_length(note) <= {MAX_REPORT_NOTE_LENGTH}",
            name="ck_content_report_note",
        ),
        CheckConstraint(
            "(status = 'open') = (resolved_at IS NULL)", name="ck_content_report_resolved"
        ),
        Index("ix_content_reports_org_status", "organization_id", "status", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<ContentReport(id={self.id}, reason={self.reason}, status={self.status})>"


class MemberBlock(Base):
    """One member has blocked another in an organization."""

    __tablename__ = "member_blocks"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    blocker_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    blocked_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "organization_id", "blocker_user_id", "blocked_user_id", name="uq_member_block"
        ),
        CheckConstraint("blocker_user_id <> blocked_user_id", name="ck_member_block_self"),
    )

    def __repr__(self) -> str:
        return f"<MemberBlock(blocker={self.blocker_user_id}, blocked={self.blocked_user_id})>"
