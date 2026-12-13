"""A meeting a bot attends without speaking, and the transcript it captures (#2093).

One row per capture: a member asks an agent to join a Google Meet or Microsoft
Teams call, a worker job opens a private Chromium in the organization's sandbox,
joins with no camera or microphone, writes a transcription notice in the call's
chat, turns the call's live captions on and writes what they show to
`meeting_transcript_lines`. The bot never speaks.

Once the notice is up the bot also records the call's audio in one-minute
segments (`meeting_audio_segments`, the bytes in file storage). Audio is kept
only to transcribe: live when the call shows no captions, and once more after
the call (the final pass), and it is deleted when `audio_expires_at` passes.
Each pass writes a numbered transcript version (`meeting_transcript_versions`):
1 is the live one, and `current_version` is the one read.

The job heartbeats `heartbeat_at` while it holds the call and polls
`stop_requested_at`, which is how `meet_leave` reaches a process that may be on
another worker. A row whose heartbeat went stale is closed by the
`reap-meetings` sweep; its browser ends on the sandbox's own idle limit.

The row belongs to the member who started it and is deleted with them: a
transcript is that person's record of what was said, not the organization's.
They may correct it - a line, who a speaker is, the version read - and every
correction bumps `revision` and is kept in `meeting_corrections`. Others read
it only through a share they were given, or through the project it was put in.

The people in a call are `meeting_participants`: every speaker the captions
named, and anyone added by e-mail. A participant is linked to a member only by
that e-mail, never by a name, since a name in a call proves nothing.

Once the transcript settles, the meeting assistant - a system agent - writes a
numbered summary (`meeting_summaries`), with the decisions taken and the action
items it heard (`meeting_task_candidates`). `current_summary` is the one read.
A person edits a summary into a version of their own, and asks for a fresh one
as another version, never over the one before. How the assistant works for a
meeting - its preset, extra instructions, whether clear tasks go straight to a
task board, and where the summary is delivered - is set for the meeting, its
series or its project (`meeting_assistant_settings`), the narrower one winning.

While it is in the call, the bot also reads the call's chat into
`meeting_chat_messages`. With `answers_chat` on, a message that mentions the
bot is a question: the meeting's agent answers it in a full run of its own as
the member who sent the bot, and the bot writes the reply in the chat.

A member's connected Google or Outlook calendar lists their coming calls. They
send a bot to one occurrence ahead of time, or set a rule
(`meeting_calendar_settings`) that sends one to every call, every call but a
one-on-one, or the series they picked. Each occurrence a bot is due for is a
`meeting_calendar_joins` row, kept in step with the calendar as the call moves
or is cancelled, and turned into a meeting when it starts.
"""

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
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

LIVE_VERSION = 1
"""The transcript version the bot writes while it is in the call."""


class FinalPassStatus(enum.StrEnum):
    """Where the after-call transcription of the recorded audio is."""

    QUEUED = "queued"
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"
    """It ran and a segment could not be transcribed; the live transcript stays the one read."""
    UNAVAILABLE = "unavailable"
    """Nothing to run it on or with: no audio was recorded, or no speech to text is chosen."""
    OFF = "off"
    """The bot recorded no audio, as the agent's configuration says: the live transcript is the record."""


class TranscriptOrigin(enum.StrEnum):
    LIVE = "live"
    FINAL = "final"
    EDIT = "edit"


class LineSource(enum.StrEnum):
    CAPTIONS = "captions"
    """The platform's live captions, with the speaker it named."""
    SPEECH_TO_TEXT = "stt"
    """The organization's speech to text on the recorded audio."""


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


class ParticipantSource(enum.StrEnum):
    """How a participant came to be known."""

    CAPTIONS = "captions"
    CALENDAR = "calendar"
    ATTENDANCE = "attendance"
    MANUAL = "manual"


class AttachmentKind(enum.StrEnum):
    NOTE = "note"
    FILE = "file"
    """A file the member uploaded through `/files`."""
    MEETING = "meeting"
    """An earlier meeting the member may read."""


class CorrectionKind(enum.StrEnum):
    LINE = "line"
    SPEAKER = "speaker"
    TITLE = "title"
    PROJECT = "project"
    VERSION = "version"
    SUMMARY = "summary"
    """An edit of a summary's text or decisions."""
    SUMMARY_VERSION = "summary_version"
    """A choice of which summary is read."""
    SERIES = "series"
    """The meeting taken out of its series."""


class AssistantPreset(enum.StrEnum):
    """What the meeting assistant listens for."""

    GENERAL = "general"
    PROJECT = "project"
    """Progress, blockers, decisions and owners of the next steps."""
    SALES = "sales"
    """The customer's needs, objections, budget, timeline and the agreed next step."""


class SummaryStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"


class SummaryOrigin(enum.StrEnum):
    ASSISTANT = "assistant"
    EDIT = "edit"


class SummaryHold(enum.StrEnum):
    """Why a summary did nothing on its own: it is ready to read, and waits for its owner."""

    TRANSCRIPT_INCOMPLETE = "transcript_incomplete"
    """Written from the captions: transcribing the recording failed or could not run."""
    CHANGED = "changed"
    """The meeting's project, settings or sources changed while it was written."""


class DeliveryEffect(enum.StrEnum):
    """Where the first summary goes on its own, as the meeting's settings say."""

    TASKS = "tasks"
    CONVERSATION = "conversation"
    NOTIFICATION = "notification"
    MEMORY = "memory"


class DeliveryStatus(enum.StrEnum):
    DELIVERED = "delivered"
    FAILED = "failed"
    """Refused; its owner can try that one again."""
    SKIPPED = "skipped"
    """Nothing to do there, or no longer the owner's to write: `detail` is a `DeliverySkip`."""


class DeliverySkip(enum.StrEnum):
    NOTHING_TO_ADD = "nothing_to_add"
    """No action item was agreed, owned by an account and cited, or each was decided already."""
    CONVERSATION_UNAVAILABLE = "conversation_unavailable"
    """The conversation is gone, archived, or no longer the owner's to write in."""
    OTHER_PROJECT = "other_project"
    """The conversation is in another project than the meeting."""
    NO_MEMORY = "no_memory"
    """The owner may not edit the project's memory, or the meeting has no agent to remember."""


class CandidateState(enum.StrEnum):
    PROPOSED = "proposed"
    ADDED = "added"
    """Written to a task board; `task_id` names the task while it exists."""
    DISMISSED = "dismissed"


class ChatAnswerStatus(enum.StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    ANSWERED = "answered"
    FAILED = "failed"
    """The run failed; `reply` holds the apology the bot writes instead."""
    SKIPPED = "skipped"
    """Past the questions one call may ask, or asked after the bot left."""


class AutoJoin(enum.StrEnum):
    """Which calls on a member's calendar get a bot without being sent one."""

    OFF = "off"
    ALL = "all"
    NOT_ONE_ON_ONE = "not_one_on_one"
    SELECTED = "selected"
    """Only occurrences of the series the member picked."""


class CalendarJoinStatus(enum.StrEnum):
    SCHEDULED = "scheduled"
    SENT = "sent"
    """The bot was sent; `meeting_id` is its meeting."""
    SKIPPED = "skipped"
    """The member said no bot for this occurrence, which a rule then leaves alone."""
    CANCELLED = "cancelled"
    """The calendar no longer has the call, or the member declined it."""
    FAILED = "failed"


class FileRemovalStatus(enum.StrEnum):
    REMOVING = "removing"
    """Queued, or failed and being tried again."""
    DONE = "done"
    FAILED = "failed"
    """Every attempt failed: the files stay until the member tries again."""


def _values(kind: type[enum.StrEnum]) -> str:
    return ", ".join(f"'{member.value}'" for member in kind)


_FINAL_STATUSES = _values(FinalPassStatus)


class MeetingSeries(Base, TimestampMixin):
    """One member's recurring meeting, and the project its meetings go to.

    A calendar's recurring event is a series by its own id (`key` is
    `calendar:<series key>`) from its first meeting, whatever link each occurrence
    has. Any other call is one by its link (`call:<link>`), made the second time the
    member sends a bot there. A meeting taken out of its series stays out.
    """

    __tablename__ = "meeting_series"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", "key", name="uq_meeting_series_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    key: Mapped[str] = mapped_column(String(2060), nullable=False)
    # The canonical link without its query, of the meeting the series was made with.
    call: Mapped[str] = mapped_column(String(2048), nullable=False)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )

    def __repr__(self) -> str:
        return f"<MeetingSeries(id={self.id}, platform={self.platform})>"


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
        CheckConstraint(
            f"final_status IS NULL OR final_status IN ({_FINAL_STATUSES})",
            name="ck_meetings_final_status",
        ),
        CheckConstraint("current_version >= 1", name="ck_meetings_current_version"),
        CheckConstraint(
            "current_summary IS NULL OR current_summary >= 1", name="ck_meetings_current_summary"
        ),
        CheckConstraint("revision >= 0", name="ck_meetings_revision"),
        Index(
            "ix_meetings_audio_expiry",
            "audio_expires_at",
            postgresql_where=text("audio_expires_at IS NOT NULL"),
        ),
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
    # Whether the bot records the call's audio, as the agent's configuration said when it was sent.
    records_audio: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Whether the sending agent answers questions asked of the bot in the call's chat.
    answers_chat: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Whether the bot's camera shows the sending agent's animated avatar.
    shows_avatar: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    final_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    final_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    audio_segments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    audio_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # How long, between the first recorded minute and the last, nothing was recorded.
    audio_gap_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Set when the bot leaves; the audio is deleted once it passes.
    audio_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    audio_deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=LIVE_VERSION)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    series_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("meeting_series.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Taken out of its series by its owner: never put in one again.
    series_left: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Bumped by every correction; a correction names the revision it was made on.
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # The summary read; none until the assistant's first one is ready.
    current_summary: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The highest summary number given out. Kept on the row rather than read off the
    # summaries, so a number - and the job keyed on it - is never reused once they
    # are deleted.
    last_summary_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # When the owner deleted that part of the meeting (#2093 Q17). Content-free, and
    # what keeps a job that was already running from writing it back.
    transcript_erased_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    summary_erased_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    records_erased_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    def __repr__(self) -> str:
        return f"<Meeting(id={self.id}, platform={self.platform}, status={self.status})>"


class MeetingTranscriptVersion(Base, TimestampMixin):
    """One pass over the meeting: the live transcript, a final pass, or a person's edit."""

    __tablename__ = "meeting_transcript_versions"
    __table_args__ = (
        UniqueConstraint("meeting_id", "number", name="uq_meeting_transcript_versions_number"),
        CheckConstraint(
            "origin IN ('live', 'final', 'edit')", name="ck_transcript_versions_origin"
        ),
        CheckConstraint(
            "status IN ('building', 'ready', 'failed')", name="ck_transcript_versions_status"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    # The speech to text a final pass used; null for the live version and for edits.
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    lines: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # The version an edit was copied from; null for a pass over the call.
    based_on: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    def __repr__(self) -> str:
        return f"<MeetingTranscriptVersion(meeting_id={self.meeting_id}, number={self.number})>"


class MeetingAudioSegment(Base):
    """One recorded minute of the call, stored at `storage_path` until the audio expires."""

    __tablename__ = "meeting_audio_segments"
    __table_args__ = (UniqueConstraint("meeting_id", "seq", name="uq_meeting_audio_segments_seq"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    # Transcribed into the live version because the call showed no captions meanwhile.
    live_transcribed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Its live transcription ended, however: the automatic summary waits for every such minute.
    live_settled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    def __repr__(self) -> str:
        return f"<MeetingAudioSegment(meeting_id={self.meeting_id}, seq={self.seq})>"


class MeetingTranscriptLine(Base):
    """One line of one transcript version: who spoke, what was said, and when.

    A caption line's speaker is the one the platform named; a speech-to-text line's
    is empty unless a caption at the same moment named one.
    """

    __tablename__ = "meeting_transcript_lines"
    __table_args__ = (
        UniqueConstraint("meeting_id", "version", "seq", name="uq_meeting_transcript_lines_seq"),
        CheckConstraint("source IN ('captions', 'stt')", name="ck_meeting_transcript_lines_source"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=LIVE_VERSION)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(
        String(16), nullable=False, default=LineSource.CAPTIONS.value
    )
    speaker: Mapped[str] = mapped_column(String(200), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    spoken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    def __repr__(self) -> str:
        return f"<MeetingTranscriptLine(meeting_id={self.meeting_id}, seq={self.seq})>"


class MeetingParticipant(Base, TimestampMixin):
    """Someone known for the call: a speaker the captions named, a person added by e-mail,
    or an invitee from the calendar, who is not known to have come until they speak.

    `user_id` is the member whose e-mail `email` is, and is never set without it.
    """

    __tablename__ = "meeting_participants"
    __table_args__ = (
        Index(
            "uq_meeting_participants_speaker",
            "meeting_id",
            "speaker",
            unique=True,
            postgresql_where=text("speaker IS NOT NULL"),
        ),
        CheckConstraint(
            f"source IN ({_values(ParticipantSource)})", name="ck_meeting_participants_source"
        ),
        CheckConstraint(
            "user_id IS NULL OR email IS NOT NULL", name="ck_meeting_participants_member_by_email"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    # The speaker as transcript lines name it; null for someone who has not spoken.
    speaker: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(String(16), nullable=False)

    def __repr__(self) -> str:
        return f"<MeetingParticipant(meeting_id={self.meeting_id}, id={self.id})>"


class MeetingShare(Base):
    """A member the meeting's owner let read it."""

    __tablename__ = "meeting_shares"

    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    shared_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    def __repr__(self) -> str:
        return f"<MeetingShare(meeting_id={self.meeting_id}, user_id={self.user_id})>"


class MeetingAttachment(Base, TimestampMixin):
    """Context for the meeting: an agenda note, an uploaded file, or an earlier meeting."""

    __tablename__ = "meeting_attachments"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'note' AND note IS NOT NULL AND chat_file_id IS NULL "
            "AND linked_meeting_id IS NULL) OR "
            "(kind = 'file' AND note IS NULL AND chat_file_id IS NOT NULL "
            "AND linked_meeting_id IS NULL) OR "
            "(kind = 'meeting' AND note IS NULL AND chat_file_id IS NULL "
            "AND linked_meeting_id IS NOT NULL)",
            name="ck_meeting_attachments_kind",
        ),
        CheckConstraint(
            "linked_meeting_id IS NULL OR linked_meeting_id <> meeting_id",
            name="ck_meeting_attachments_not_itself",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("meetings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    chat_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chat_files.id", ondelete="CASCADE"), nullable=True
    )
    linked_meeting_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=True
    )
    added_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    def __repr__(self) -> str:
        return f"<MeetingAttachment(meeting_id={self.meeting_id}, kind={self.kind})>"


class MeetingCorrection(Base):
    """One correction to a meeting, with what it changed: its history (#2093 Q22)."""

    __tablename__ = "meeting_corrections"
    __table_args__ = (
        Index("ix_meeting_corrections_meeting_revision", "meeting_id", "revision"),
        CheckConstraint(f"kind IN ({_values(CorrectionKind)})", name="ck_meeting_corrections_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # The meeting's revision the correction produced.
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # What was corrected: `<version>:<seq>` for a line, the speaker's label for a speaker.
    target: Mapped[str | None] = mapped_column(String(200), nullable=True)
    before: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    after: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    def __repr__(self) -> str:
        return f"<MeetingCorrection(meeting_id={self.meeting_id}, revision={self.revision})>"


class MeetingSummary(Base, TimestampMixin):
    """One numbered summary of a meeting: the assistant's, or a person's edit of one."""

    __tablename__ = "meeting_summaries"
    __table_args__ = (
        UniqueConstraint("meeting_id", "number", name="uq_meeting_summaries_number"),
        CheckConstraint("number >= 1", name="ck_meeting_summaries_number"),
        CheckConstraint(
            f"status IN ({_values(SummaryStatus)})", name="ck_meeting_summaries_status"
        ),
        CheckConstraint(
            f"origin IN ({_values(SummaryOrigin)})", name="ck_meeting_summaries_origin"
        ),
        CheckConstraint(
            f"held IS NULL OR held IN ({_values(SummaryHold)})", name="ck_meeting_summaries_held"
        ),
        CheckConstraint(
            f"preset IS NULL OR preset IN ({_values(AssistantPreset)})",
            name="ck_meeting_summaries_preset",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    preset: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # The transcript version it was written from.
    transcript_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The summary an edit was copied from.
    based_on: Mapped[int | None] = mapped_column(Integer, nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decisions: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    decision_lines: Mapped[list[int | None]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    """The transcript line each decision was said in, in `decisions`' order; null where
    the assistant named none, or a person wrote the decision."""
    # The project the assistant thinks the meeting belongs to, for its owner to accept.
    proposed_project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )
    # The same run's id with no foreign key: run retention clears `run_id`, while the
    # decisions the run remembered still name it and go with the summary.
    memory_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    held: Mapped[str | None] = mapped_column(String(32), nullable=True)
    """A `SummaryHold`: why it added no task, posted nothing and kept nothing in memory."""
    deliveries: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    """What delivering it did, one `{effect, status, detail, at}` per `DeliveryEffect` tried."""
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    def __repr__(self) -> str:
        return (
            f"<MeetingSummary(meeting_id={self.meeting_id}, number={self.number}, "
            f"status={self.status})>"
        )


class MeetingTaskCandidate(Base, TimestampMixin):
    """An action item the assistant heard, until a person adds it to a task board or not."""

    __tablename__ = "meeting_task_candidates"
    __table_args__ = (
        Index("ix_meeting_task_candidates_meeting", "meeting_id", "summary_number"),
        CheckConstraint(
            f"state IN ({_values(CandidateState)})", name="ck_meeting_task_candidates_state"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False
    )
    summary_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Who the assistant heard take it on, as the transcript names them.
    assignee_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # That person's account, only when they are a participant matched by e-mail.
    assignee_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    """The day it was promised for: a calendar day, not a moment in any time zone."""
    # The line of the transcript version the summary read where it was said.
    line_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Whether the assistant was sure it was agreed, with an owner: what automatic adding takes.
    clear: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    task_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("virtual_table_records.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The task board's table the task was written to, for a link to it: no task changes table.
    task_table_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    def __repr__(self) -> str:
        return f"<MeetingTaskCandidate(meeting_id={self.meeting_id}, state={self.state})>"


class MeetingAssistantSettings(Base, TimestampMixin):
    """How the assistant works for one meeting, one series or one project.

    Every field may be left unset, which takes it from the wider scope: a
    meeting's from its series, a series' from its project, a project's from the
    platform's defaults.
    """

    __tablename__ = "meeting_assistant_settings"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(meeting_id, series_id, project_id) = 1",
            name="ck_meeting_assistant_settings_one_scope",
        ),
        CheckConstraint(
            f"preset IS NULL OR preset IN ({_values(AssistantPreset)})",
            name="ck_meeting_assistant_settings_preset",
        ),
        Index(
            "uq_meeting_assistant_settings_meeting",
            "meeting_id",
            unique=True,
            postgresql_where=text("meeting_id IS NOT NULL"),
        ),
        Index(
            "uq_meeting_assistant_settings_series",
            "series_id",
            unique=True,
            postgresql_where=text("series_id IS NOT NULL"),
        ),
        Index(
            "uq_meeting_assistant_settings_project",
            "project_id",
            unique=True,
            postgresql_where=text("project_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    meeting_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=True
    )
    series_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meeting_series.id", ondelete="CASCADE"), nullable=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    preset: Mapped[str | None] = mapped_column(String(16), nullable=True)
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_add_tasks: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    post_to_conversation: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    notify: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    remember_decisions: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    def __repr__(self) -> str:
        scope = self.meeting_id or self.series_id or self.project_id
        return f"<MeetingAssistantSettings(scope={scope})>"


class MeetingChatMessage(Base):
    """A message somebody wrote in the call's chat while the bot was in it.

    One that mentions the bot is a question (`answer_status` set): the agent's
    reply is kept with it, and `replied_at` says when the bot wrote it in the chat.
    """

    __tablename__ = "meeting_chat_messages"
    __table_args__ = (
        UniqueConstraint("meeting_id", "seq", name="uq_meeting_chat_messages_seq"),
        CheckConstraint(
            f"answer_status IS NULL OR answer_status IN ({_values(ChatAnswerStatus)})",
            name="ck_meeting_chat_messages_answer_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    sender: Mapped[str | None] = mapped_column(String(200), nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    said_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    answer_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # False when the bot could not write the reply: the chat was off or gone.
    reply_sent: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    def __repr__(self) -> str:
        return f"<MeetingChatMessage(meeting_id={self.meeting_id}, seq={self.seq})>"


class MeetingCalendarSettings(Base, TimestampMixin):
    """A member's calendar rule: which of their calls get a bot, and which agent sends it."""

    __tablename__ = "meeting_calendar_settings"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_meeting_calendar_settings_user"),
        CheckConstraint(
            f"auto_join IN ({_values(AutoJoin)})", name="ck_meeting_calendar_settings_auto_join"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    auto_join: Mapped[str] = mapped_column(String(16), nullable=False, default=AutoJoin.OFF.value)
    # The agent that sends the bot; none is the organization's AgenticOS agent.
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="SET NULL"), nullable=True
    )
    # The series a `selected` rule sends a bot to, as the calendar names them.
    series_keys: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    # When the sweep last read this member's calendars.
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sync_error: Mapped[str | None] = mapped_column(String(500), nullable=True)

    def __repr__(self) -> str:
        return f"<MeetingCalendarSettings(user_id={self.user_id}, auto_join={self.auto_join})>"


class MeetingCalendarJoin(Base, TimestampMixin):
    """One calendar occurrence a bot is due for, or was kept from."""

    __tablename__ = "meeting_calendar_joins"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "user_id", "event_key", name="uq_meeting_calendar_joins_event"
        ),
        CheckConstraint(
            f"status IN ({_values(CalendarJoinStatus)})", name="ck_meeting_calendar_joins_status"
        ),
        Index(
            "ix_meeting_calendar_joins_due",
            "starts_at",
            postgresql_where=text("status = 'scheduled'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # `<connected account id>:<the calendar's id for the occurrence>`.
    event_key: Mapped[str] = mapped_column(String(600), nullable=False)
    # The recurring event the occurrence belongs to, when it is one.
    series_key: Mapped[str | None] = mapped_column(String(600), nullable=True)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    platform: Mapped[str] = mapped_column(String(16), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # The invitees as `{"email", "name"}`, who become the meeting's known participants.
    attendees: Mapped[list[dict[str, str]]] = mapped_column(JSONB, nullable=False, default=list)
    # `manual` when the member sent it, `rule` when their calendar rule did.
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    meeting_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meetings.id", ondelete="SET NULL"), nullable=True
    )
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)

    def __repr__(self) -> str:
        return f"<MeetingCalendarJoin(id={self.id}, status={self.status})>"


class MeetingFileRemoval(Base, TimestampMixin):
    """Removing a meeting's audio files from storage, which outlives the request to delete them.

    The rows go in the request; the files go after it commits, in a job that can
    fail. This row tells the member which: until it is `done`, the files are still
    stored. It names no title or person, since the meeting it was may be gone.
    """

    __tablename__ = "meeting_file_removals"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({_values(FileRemovalStatus)})", name="ck_meeting_file_removals_status"
        ),
        Index("ix_meeting_file_removals_user", "user_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # No foreign key: a deleted meeting's row is gone before its files are.
    meeting_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    # The whole meeting was deleted, rather than only its audio.
    whole: Mapped[bool] = mapped_column(Boolean, nullable=False)
    meeting_created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=FileRemovalStatus.REMOVING
    )
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return f"<MeetingFileRemoval(id={self.id}, status={self.status})>"
