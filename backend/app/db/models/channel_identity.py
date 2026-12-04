"""ChannelIdentity model - maps platform user → app user (PostgreSQL async)."""

import uuid

from sqlalchemy import Boolean, ForeignKey, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class ChannelIdentity(Base, TimestampMixin):
    """Mapping between a platform user and an app user account."""

    __tablename__ = "channel_identities"
    __table_args__ = (
        UniqueConstraint(
            "platform", "platform_user_id", "server_url", name="uq_channel_identity_platform_user"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    platform: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    server_url: Mapped[str] = mapped_column(
        String(500), nullable=False, default="", server_default=""
    )
    """Matrix's asserting homeserver; empty retains other platforms' global keys."""
    platform_user_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    platform_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    platform_display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    vouch_declined: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    """Its owner unlinked it, so a platform's vouch does not link it again (#3736).

    Cleared when they link it themselves."""
    vouched_username: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    """The provider username a vouch linked it by, while that link stands (#3736).

    Gone with any other change of `user_id`. When the name comes to name nobody,
    the links made by it are undone (`channel_identity.unlink_vouched_by`)."""
    authorization_generation: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )

    def __repr__(self) -> str:
        return f"<ChannelIdentity(id={self.id}, platform={self.platform}, platform_user_id={self.platform_user_id})>"
