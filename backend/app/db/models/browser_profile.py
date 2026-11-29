"""Private browser profile keys, retained as cleanup receipts after owner deletion."""

from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class BrowserProfile(Base, TimestampMixin):
    """A logical profile survives GUI sleep; its immutable owner seals its key.

    Nullable parent references are cleanup signals, not transfers of ownership.
    The sweep retains the encrypted receipt until remote erasure succeeds.
    """

    __tablename__ = "browser_profiles"
    __table_args__ = (
        CheckConstraint(
            "organization_id IS NULL OR organization_id = vault_organization_id",
            name="vault_organization",
        ),
        CheckConstraint("user_id IS NULL OR user_id = vault_user_id", name="vault_user"),
        CheckConstraint("scope IN ('conversation','user','agent')", name="scope"),
        Index(
            "browser_profiles_active_scope_idx",
            "organization_id",
            "user_id",
            "connection_id",
            "logical_key",
            unique=True,
            postgresql_where=text("NOT invalidated"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organization_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="SET NULL")
    )
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    connection_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("sandbox_connections.id", ondelete="SET NULL")
    )
    agent_id: Mapped[UUID | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    conversation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL")
    )
    vault_organization_id: Mapped[UUID] = mapped_column()
    vault_user_id: Mapped[UUID] = mapped_column()
    scope: Mapped[str] = mapped_column(String(16))
    logical_key: Mapped[str] = mapped_column(String(64))
    sealed_state: Mapped[str] = mapped_column(Text)
    secret_key_version: Mapped[int] = mapped_column(Integer)
    invalidated: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    def __repr__(self) -> str:
        return f"<BrowserProfile(id={self.id}, scope={self.scope}, invalidated={self.invalidated})>"
