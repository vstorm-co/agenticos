"""What people keep, decide and plan inside a room, beside its messages (#3902)."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
)
from sqlalchemy import text as sql
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class RoomMark(Base):
    """A message the room keeps at hand: pinned, or agreed on as a decision.

    One table, because both are a member's statement about one message, read and
    taken back by the same rules. A message may be both.
    """

    __tablename__ = "room_marks"
    __table_args__ = (
        CheckConstraint("kind IN ('pin', 'decision')", name="ck_room_mark_kind"),
        Index("ix_room_marks_room", "conversation_id", "created_at"),
    )

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    text: Mapped[str] = mapped_column(String(500), nullable=False)
    """What was agreed, in the marker's words, or the opening of a pinned message."""
    marked_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql("clock_timestamp()"), nullable=False
    )

    def __repr__(self) -> str:
        return f"<RoomMark(message={self.message_id}, kind={self.kind})>"


class RoomPoll(Base):
    """A question with answers to choose from, hung on the message that asks it."""

    __tablename__ = "room_polls"
    __table_args__ = (Index("ix_room_polls_room", "conversation_id", "created_at"),)

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    question: Mapped[str] = mapped_column(String(300), nullable=False)
    options: Mapped[list[str]] = mapped_column(ARRAY(String(200)), nullable=False)
    multiple: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sql("false")
    )
    asked_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    """Who may close it: its author, or whoever had the agent ask it."""
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql("clock_timestamp()"), nullable=False
    )

    def __repr__(self) -> str:
        return f"<RoomPoll(message={self.message_id}, options={len(self.options)})>"


class RoomPollVote(Base):
    """One person's choice of one answer. Choosing several is several rows."""

    __tablename__ = "room_poll_votes"

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("room_polls.message_id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    choice: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)

    def __repr__(self) -> str:
        return f"<RoomPollVote(poll={self.message_id}, user={self.user_id}, choice={self.choice})>"


class RoomScheduledPost(Base, TimestampMixin):
    """A person's message waiting for its hour. Its author alone sees it until then.

    The row is what will be sent: deleting it cancels the job that finds nothing,
    and a post that could not be sent keeps the reason for its author.
    """

    __tablename__ = "room_scheduled_posts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["conversations.organization_id", "conversations.id"],
            ondelete="CASCADE",
            name="fk_room_scheduled_post_room",
        ),
        Index("ix_room_scheduled_posts_author", "author_id", "conversation_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    author_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    mentioned_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, server_default=sql("'{}'::uuid[]")
    )
    send_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    refusal: Mapped[str | None] = mapped_column(String(300), nullable=True)

    def __repr__(self) -> str:
        return f"<RoomScheduledPost(id={self.id}, send_at={self.send_at})>"


class RoomCall(Base):
    """People talking in a room by voice. The sound goes between them, never through here."""

    __tablename__ = "room_calls"
    __table_args__ = (
        # Two people pressing Call at once join one call, not two.
        Index(
            "uq_room_call_live",
            "conversation_id",
            unique=True,
            postgresql_where=sql("ended_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    participant_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), nullable=False, server_default=sql("'{}'::uuid[]")
    )
    """Everybody who joined, in order: who the note afterwards says took part."""
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    """What the people in the call agreed, written by any of them while it goes on."""
    notes_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    """Who wrote them last, and so whose the decision they become is."""
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql("clock_timestamp()"), nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    """The message the room reads the call from, posted as it starts."""
    minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """How long it lasted; none while it goes on, or where nobody was left to see it end."""

    def __repr__(self) -> str:
        return f"<RoomCall(id={self.id}, room={self.conversation_id})>"
