"""A web app an agent runs in its sandbox, shown to the people in its chat (#3184).

The row is the authority for the preview host. sandboxd knows a registration id
and a port; it cannot know that the conversation behind its session was deleted,
or that the person looking at the app left the organization. The proxy reads
every decision from here and the conversation, never from the host name alone.
"""

import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin

SandboxPreviewState = Literal["starting", "ready", "stopped", "expired", "error", "closed"]


class SandboxPreview(Base, TimestampMixin):
    """One port of one conversation workspace, served on a host of its own."""

    __tablename__ = "sandbox_previews"
    __table_args__ = (
        CheckConstraint(
            "state IN ('starting', 'ready', 'stopped', 'expired', 'error', 'closed')",
            name="state",
        ),
        CheckConstraint("port BETWEEN 1 AND 65535", name="port"),
        # The conversation and workspace are the preview's own organization's: a
        # write that crossed tenants is a database error, not a row the proxy
        # would then read its authority from.
        ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["conversations.organization_id", "conversations.id"],
            name="fk_sandbox_preview_conversation_tenant",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "agent_workspace_id"],
            ["agent_workspaces.organization_id", "agent_workspaces.id"],
            name="fk_sandbox_preview_workspace_tenant",
            ondelete="CASCADE",
        ),
        # sandboxd keeps one registration per session, so a workspace has at most
        # one open preview; opening another closes the first.
        Index(
            "uq_sandbox_preview_open_workspace",
            "agent_workspace_id",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), nullable=False, index=True
    )
    agent_workspace_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    """The member whose run opened it; access is the conversation's, not theirs."""
    remote_id: Mapped[str] = mapped_column(String(128), nullable=False)
    """sandboxd's registration id. Never sent to a browser."""
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    path: Mapped[str] = mapped_column(String(2048), nullable=False, default="/")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    state: Mapped[SandboxPreviewState] = mapped_column(String(16), nullable=False)
    """The last state sandboxd reported. `expired` and `closed` are also set here."""
    reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    """Fixed when opened. Traffic does not extend it; the agent opens it again."""
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
