"""ChatFile database model - stores metadata for files uploaded in chat."""

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class ChatFile(Base, TimestampMixin):
    """Tracks files uploaded by users in chat conversations."""

    __tablename__ = "chat_files"
    __table_args__ = (
        CheckConstraint(
            "read_status IN ('ready', 'pending', 'failed', 'unread')",
            name="read_status",
        ),
        Index(
            "ix_chat_files_pending_embed",
            "source_embed_id",
            "created_at",
            postgresql_where=text("source_embed_id IS NOT NULL AND message_id IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
    )
    """The organization the file was uploaded in, whose document parser reads it. Null
    for an upload with no organization behind it, which the built-in reader reads."""
    source_embed_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    """Retain the upload origin after page deletion so abandoned files still expire."""
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)
    parsed_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    read_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="ready", server_default="ready"
    )
    """Where `parsed_content` stands: `ready` (read, or nothing to read), `pending` (a
    document parser is reading it in the background), `failed` (it could not be read;
    `read_error` says why) or `unread` (its reader is `none`, so it is the file only)."""
    read_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    """Which reader `read_status` is about - `builtin`, `none` or `connection:<id>` -
    for a document whose text depends on it; null for a file whose text does not (plain
    text, an image, an archive). A turn whose agent reads with another reader reads it
    again, so one file can serve two agents that read differently."""
    read_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    """Why the reader failed, in our own words: never what the server answered."""
    read_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    """The background read a `pending` row waits for. Only that read settles it: an
    earlier one finishing, or its lost-job settler running late, after a turn queued
    another, settles nothing (Codex on #3991)."""

    def __repr__(self) -> str:
        return f"<ChatFile(id={self.id}, filename={self.filename}, type={self.file_type})>"
