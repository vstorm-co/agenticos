"""A comment on a table record, shown on the record's page (#3900)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin

MAX_COMMENT_LENGTH = 10_000


class RecordComment(Base, TimestampMixin):
    """One comment, or a reply to one, on a record anybody who can view its table reads.

    A reply names its thread's first comment in `parent_id`; threads are one level
    deep. `author_user_id` is the member the comment was written as, who alone may
    edit it, and `source` says who or what wrote it, as a record's
    `updated_source` does, so an agent's answer in a thread is named as the agent.
    `mentions` keeps the people it named as `[{"id", "name"}]`, as they were then.
    `updated_at` is the last edit. Deleting the record deletes its comments, and a
    first comment takes its replies with it.
    """

    __tablename__ = "record_comments"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    table_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    record_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("virtual_table_records.id", ondelete="CASCADE"),
        nullable=False,
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("record_comments.id", ondelete="CASCADE"), nullable=True
    )
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    source: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    mentions: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            ondelete="CASCADE",
            name="record_comments_org_table_fkey",
        ),
        Index("record_comments_record_created_idx", "record_id", "created_at"),
        Index("record_comments_parent_idx", "parent_id"),
        CheckConstraint(
            f"char_length(body) BETWEEN 1 AND {MAX_COMMENT_LENGTH}", name="body_length"
        ),
    )

    def __repr__(self) -> str:
        return f"<RecordComment(id={self.id}, record_id={self.record_id})>"


AnswerDecision = Literal["posted", "dismissed"]


class RecordCommentAnswer(Base):
    """What the person who asked an agent in a record's thread did with its answer.

    An agent asked with `@` in a comment does not post its own answer: what it read
    was written by whoever could comment, and it ran with the asker's authority, so
    the asker reads the answer first and posts or dismisses it. One row per run
    request (`background_jobs.id`, not a foreign key: finished jobs are pruned),
    written once; a request without one is still waiting for its asker.
    `comment_id` is the reply it was posted as.
    """

    __tablename__ = "record_comment_answers"

    request_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    record_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("virtual_table_records.id", ondelete="CASCADE"),
        nullable=False,
    )
    comment_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("record_comments.id", ondelete="SET NULL"), nullable=True
    )
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("decision IN ('posted', 'dismissed')", name="decision"),
        Index("record_comment_answers_record_idx", "record_id"),
    )
