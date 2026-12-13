"""An agent filling one column of a table, cell by cell (#3900)."""

import enum
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class FillState(enum.StrEnum):
    RUNNING = "running"
    DONE = "done"
    STOPPED = "stopped"


class FillStop(enum.StrEnum):
    """Why a fill stopped before its last cell."""

    # A person pressed Stop.
    ASKED = "asked"
    # The agent's or the organization's budget was spent; the cells left stay queued.
    BUDGET = "budget"
    # The table's cells for the day were used up.
    LIMIT = "limit"
    # The member it runs as can no longer edit the table or run the agent.
    ACCESS = "access"
    # The column no longer has this fill: archived, retyped, or set to another agent.
    CHANGED = "changed"
    # Its job ended for good - every attempt failed or timed out - with cells left.
    FAILED = "failed"


class FillTrigger(enum.StrEnum):
    MANUAL = "manual"
    ADDED = "added"
    CHANGED = "changed"


class TableColumnFill(Base):
    """One fill of one column: the cells queued, how far it got, and what it cost.

    `pending` holds the records still to fill, in order, each as
    `{"record", "user", "key"}`: the member it is asked as, with their access and
    budget, and the API key they wrote with, if any, whose scopes bound it. That is
    whoever's write or start queued it last, never the member who set the column up.
    The worker takes the first, writes its cell, and removes it in the same
    transaction, so a restart neither loses a cell nor fills one twice. Only one fill
    of a column runs at a time: a record queued while one runs joins its queue.
    `runs_as_user_id` is the member whose write or start began the fill, told when
    its cells need review.
    """

    __tablename__ = "table_column_fills"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    table_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    column_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    agent_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    runs_as_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    trigger: Mapped[str] = mapped_column(String(16), nullable=False)
    refill: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    refill_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    """When the refill this one carries on began: the rest of a refill is what that
    first one has not reached, however many fills it takes (#3959 review)."""
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    stop_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    pending: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    filled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    review: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal(0), server_default="0"
    )
    # Stamped when written: a fill started in the transaction that stopped another
    # is later than it, so the latest fill is the running one (#3959 review).
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), onupdate=func.clock_timestamp(), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            ondelete="CASCADE",
            name="table_column_fills_org_table_fkey",
        ),
        Index("table_column_fills_column_idx", "table_id", "column_id", "created_at"),
        Index(
            "uq_table_column_fills_running",
            "column_id",
            unique=True,
            postgresql_where=text("state = 'running'"),
        ),
        CheckConstraint("state IN ('running', 'done', 'stopped')", name="state"),
        CheckConstraint(
            "stop_reason IS NULL OR stop_reason IN "
            "('asked', 'budget', 'limit', 'access', 'changed', 'failed')",
            name="stop_reason",
        ),
        CheckConstraint("trigger IN ('manual', 'added', 'changed')", name="trigger"),
        CheckConstraint(
            "total >= 0 AND filled >= 0 AND review >= 0 AND failed >= 0 AND skipped >= 0",
            name="counts",
        ),
    )

    def __repr__(self) -> str:
        return f"<TableColumnFill(column={self.column_id}, state={self.state})>"


class TableFillAttempt(Base):
    """One cell a fill took to ask an agent about, counted against the table's day.

    Written in the transaction that takes the cell, before the model is called, so
    two columns of one table cannot both pass the last free place of the day: the
    daily limit counts the cells attempted in the last 24 hours by when each was
    taken, not the cells settled by fills started in that window (#3959 review).
    Rows older than a day are deleted as new ones are written.
    """

    __tablename__ = "table_fill_attempts"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    table_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            ondelete="CASCADE",
            name="table_fill_attempts_org_table_fkey",
        ),
        Index("table_fill_attempts_table_idx", "table_id", "created_at"),
    )
