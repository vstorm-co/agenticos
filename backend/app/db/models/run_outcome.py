"""What came of a run, reported after it ended (#3959).

A run's answer is judged when it is read; whether it worked is often known only
later - the customer replied, the deal closed, the invoice was paid. A report is
that later fact, attached to the run by whoever learned it: an integration over
the API, or an agent with the platform tool. One report per run and label, so a
system that reports the same outcome again corrects it rather than adding one.

A `bad` report counts as evidence the way a down-rating does: Improve reads it,
and the cases Improve draws from evidence carry its note.
"""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class RunOutcomeReport(Base, TimestampMixin):
    """One later outcome of one run."""

    __tablename__ = "run_outcome_reports"
    __table_args__ = (
        UniqueConstraint("run_id", "label"),
        CheckConstraint("verdict IN ('good', 'bad', 'neutral')", name="verdict"),
        CheckConstraint("source IN ('api', 'tool')", name="source"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    label: Mapped[str] = mapped_column(String(60), nullable=False)
    """What the outcome is about, as a slug: `reply_received`, `deal_won`."""
    verdict: Mapped[str] = mapped_column(String(8), nullable=False)
    value: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    """A measured amount, when the outcome has one: the deal's size, minutes saved."""
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(8), nullable=False)
    reported_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    """Whose credential reported it; their words in `note` leave with them."""
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    """When the outcome happened, which may be well before it was reported."""
