"""A meeting a listen-only bot attends, and the transcript it captures (#2093).

One row per capture: a member asks an agent to join a Google Meet or Microsoft
Teams call, a worker job opens a private Chromium in the organization's sandbox,
joins with no camera or microphone, writes a transcription notice in the call's
chat, turns the call's live captions on and writes what they show to
`meeting_transcript_lines`. The bot never speaks.

The job heartbeats `heartbeat_at` while it holds the call and polls
`stop_requested_at`, which is how `meet_leave` reaches a process that may be on
another worker. A row whose heartbeat went stale is closed by the
`reap-meetings` sweep; its browser ends on the sandbox's own idle limit.

The row belongs to the member who started it and is deleted with them: a
transcript is that person's record of what was said, not the organization's.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class MeetingStatus(enum.StrEnum):
    """Where the bot is. `joining`, `waiting` and `in_call` are the active ones."""

    JOINING = "joining"
    WAITING = "waiting"
    """Asked to join; the host has not let it in yet."""
    IN_CALL = "in_call"
    ENDED = "ended"
    FAILED = "failed"


ACTIVE_MEETING_STATUSES = (MeetingStatus.JOINING, MeetingStatus.WAITING, MeetingStatus.IN_CALL)


class MeetingLeaveReason(enum.StrEnum):
    """Why the bot left, in words a status can show."""

    REQUESTED = "requested"
    DURATION = "duration"
    LOBBY_TIMEOUT = "lobby_timeout"
    DENIED = "denied"
    REMOVED = "removed"
    CALL_ENDED = "call_ended"
    ALONE = "alone"
    SILENT = "silent"
    """Nobody spoke for a long while: the people left, and Meet still counts other notetakers."""
    PAGE_CLOSED = "page_closed"
    MEMBER_INACTIVE = "member_inactive"
    ERROR = "error"
    REAPED = "reaped"
    """The process holding the call stopped; the sweep closed the row."""
    NO_CHAT_NOTICE = "no_chat_notice"
    """The call's chat did not show the transcription notice, so the bot left before any caption."""


class Meeting(Base, TimestampMixin):
    __tablename__ = "meetings"
    __table_args__ = (
        Index("ix_meetings_org_created", "organization_id", "created_at"),
        Index(
            "ix_meetings_active",
            "heartbeat_at",
            postgresql_where=text("status IN ('joining', 'waiting', 'in_call')"),
        ),
        CheckConstraint("platform IN ('google_meet', 'teams')", name="ck_meetings_platform"),
        CheckConstraint(
            "status IN ('joining', 'waiting', 'in_call', 'ended', 'failed')",
            name="ck_meetings_status",
        ),
        CheckConstraint(
            "leave_reason IS NULL OR leave_reason IN ('requested', 'duration', 'lobby_timeout', "
            "'denied', 'removed', 'call_ended', 'alone', 'silent', 'page_closed', 'member_inactive', "
            "'error', 'reaped', 'no_chat_notice')",
            name="ck_meetings_leave_reason",
        ),
        CheckConstraint("max_seconds > 0", name="ck_meetings_max_seconds"),
        CheckConstraint("transcript_lines >= 0", name="ck_meetings_transcript_lines"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The tool call that asked, so a retried call joins once.
    request_key: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, unique=True)
    sandbox_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sandbox_connections.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    guest_name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Sent from a run that is the member, privately, so the bot may start with their
    # saved Google sign-in rather than as a guest.
    signed_in: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    caption_language: Mapped[str | None] = mapped_column(String(64), nullable=True)
    caption_language_applied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    lobby_timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    captions_on: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Whether the call's chat shows the bot's transcription notice; null until it is let in.
    chat_notice_sent: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Whether Meet let it in as the member's account rather than as a guest; null until
    # it is let in. `signed_in` only says it was allowed to try.
    joined_as_account: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    transcript_lines: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    leave_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_caption_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stop_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return f"<Meeting(id={self.id}, platform={self.platform}, status={self.status})>"


class MeetingTranscriptLine(Base):
    """One caption line: who Meet said spoke, what it showed, and when it settled."""

    __tablename__ = "meeting_transcript_lines"
    __table_args__ = (
        UniqueConstraint("meeting_id", "seq", name="uq_meeting_transcript_lines_seq"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker: Mapped[str] = mapped_column(String(200), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    spoken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    def __repr__(self) -> str:
        return f"<MeetingTranscriptLine(meeting_id={self.meeting_id}, seq={self.seq})>"
