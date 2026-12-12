"""One person's pinned agent."""

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.agent import Agent
    from app.db.models.user import User


class AgentPin(Base, TimestampMixin):
    """A row per (person, agent): an agent kept at the top of their chat sidebar.

    The person's, for the reason a favourite conversation is: an agent is shared
    by its organization, and one member pinning it must not move it for anybody
    else. A pin grants nothing - the sidebar still lists only agents its reader
    may run, so a pin on an agent whose grant was withdrawn just stops showing.

    Both keys cascade, and the pair is the primary key, so pinning twice is the
    same row.
    """

    __tablename__ = "agent_pins"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )

    user: Mapped[User] = relationship("User", foreign_keys="AgentPin.user_id")
    agent: Mapped[Agent] = relationship("Agent", foreign_keys="AgentPin.agent_id")

    def __repr__(self) -> str:
        return f"<AgentPin(user_id={self.user_id}, agent_id={self.agent_id})>"
