"""An emoji somebody put on a chat message."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.user import User


class MessageReaction(Base):
    """One person's one emoji on one message - an agent's answer or anybody's turn.

    Social, not a verdict: the quality signal stays `MessageRating`. A person may
    put several different emoji on a message, each once.
    """

    __tablename__ = "message_reactions"
    __table_args__ = (
        UniqueConstraint("message_id", "user_id", "emoji", name="uq_message_reaction"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    emoji: Mapped[str] = mapped_column(String(16), nullable=False)
    # The statement's clock, not the transaction's: `now()` gives every reaction
    # written in one transaction the same instant, and groups are ordered by it.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False
    )

    user: Mapped[User] = relationship("User", foreign_keys="MessageReaction.user_id")

    def __repr__(self) -> str:
        return f"<MessageReaction(id={self.id}, emoji={self.emoji})>"
