"""ConversationMember model - who is in a room (#3902)."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ConversationMember(Base):
    """One person's place in a room.

    Membership is the whole of a room's access: members read and write it, and
    its `owner` members manage it. The organization is part of the key to the
    room, so a row cannot put somebody into another organization's room.
    """

    __tablename__ = "conversation_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["conversations.organization_id", "conversations.id"],
            ondelete="CASCADE",
            name="fk_conversation_member_room",
        ),
        CheckConstraint("role IN ('owner', 'member')", name="ck_conversation_member_role"),
        # "My rooms" in the sidebar reads by person within an organization.
        Index("ix_conversation_members_user_org", "user_id", "organization_id"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="member")
    muted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    joined_at: Mapped[datetime] = mapped_column(
        # The time of the write, not of its transaction (`now()`): a room's
        # creator and the people named with it join in one transaction, and who
        # joined first decides who inherits the room when its last owner leaves.
        DateTime(timezone=True),
        server_default=text("clock_timestamp()"),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<ConversationMember(room={self.conversation_id}, user={self.user_id}, role={self.role})>"
