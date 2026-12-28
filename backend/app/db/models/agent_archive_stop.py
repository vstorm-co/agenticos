"""What archiving an agent turned off, so restoring it can offer to turn each back on.

Archiving an agent stops what runs for it: its routines and watches are archived,
its eval suites paused, its channel bindings and embeds switched off, its planned
tasks cancelled. Only what was on is touched, and each is recorded here. After a restore the agent's page
lists exactly these - not a routine somebody had paused for reasons of their own -
with a way to turn each on again.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

ARCHIVE_STOP_KINDS = ("routine", "watch", "eval_suite", "exposure", "embed", "task")
"""What an agent's archive can turn off; the check below and the cascade name each one."""


class AgentArchiveStop(Base):
    """One item an agent's archive turned off, until it is turned on again or goes."""

    __tablename__ = "agent_archive_stops"
    __table_args__ = (
        UniqueConstraint("agent_id", "kind", "item_id", name="uq_agent_archive_stop_item"),
        CheckConstraint(
            "kind IN (" + ", ".join(f"'{kind}'" for kind in ARCHIVE_STOP_KINDS) + ")",
            name="ck_agent_archive_stop_kind",
        ),
        Index("ix_agent_archive_stops_agent", "organization_id", "agent_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # The routine, watch, suite, binding or embed; no foreign key, being any of five.
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    stopped_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    def __repr__(self) -> str:
        return f"<AgentArchiveStop(agent={self.agent_id}, kind={self.kind}, item={self.item_id})>"
