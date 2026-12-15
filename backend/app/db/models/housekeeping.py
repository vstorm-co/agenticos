"""Housekeeping: what the platform suggests cleaning up, and what people chose to keep.

A nightly pass (`app.services.housekeeping`) compares every organization's
resources against its thresholds and writes one open finding per resource and
rule. A person answers a finding by acting on the resource through its own page,
by recording a Keep that hides every finding on that resource for the whole
organization, by snoozing it for themselves, or by choosing never to be reminded
about the resource again.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import JsonValue
from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

READ_DAY_TYPES = ("routine", "watch", "knowledge_base")
"""The resources whose output is read or searched, so whose read days are recorded."""

READ_DAYS_STARTED = "housekeeping_read_days_started"
"""The `usage_aggregations` row holding when read days began to be recorded.

No read day older than this is known, so "read every ~N days" divides by the
days since then rather than by its whole window."""

KEEP_REASONS = ("seasonal", "used_outside_platform", "other")
"""Why somebody kept a resource the engine flagged; the check below names each one."""


class HousekeepingFinding(Base):
    """One suggestion about one resource, open until its rule stops holding.

    No foreign key to the resource, which may live in any of a dozen tables: the
    nightly pass closes a finding whose resource is gone. `owner_user_id` marks a
    personal resource (an API key, a watch, a personal connection), whose finding
    is shown to that person alone whatever the reader's permissions.
    `evidence_as_of` is the instant the usage data behind it was aggregated
    through, which the console shows as "as of".
    """

    __tablename__ = "housekeeping_findings"
    __table_args__ = (
        Index(
            "uq_housekeeping_findings_open",
            "organization_id",
            "resource_type",
            "resource_id",
            "rule",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
        Index("ix_housekeeping_findings_listing", "organization_id", "closed_at", "resource_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    rule: Mapped[str] = mapped_column(String(48), nullable=False)
    reason_key: Mapped[str] = mapped_column(String(64), nullable=False)
    params: Mapped[dict[str, JsonValue]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    estimated_monthly_usd: Mapped[Decimal | None] = mapped_column(Numeric(38, 6), nullable=True)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    evidence_as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<HousekeepingFinding(type={self.resource_type}, id={self.resource_id}, "
            f"rule={self.rule}, closed={self.closed_at is not None})>"
        )


class HousekeepingKeep(Base):
    """A decision that a resource stays, shared by the whole organization.

    While active (not revoked, not expired) no finding is raised on the resource.
    The note is personal data of its author and is erased with them.
    """

    __tablename__ = "housekeeping_keeps"
    __table_args__ = (
        CheckConstraint(
            "reason IN (" + ", ".join(f"'{reason}'" for reason in KEEP_REASONS) + ")",
            name="ck_housekeeping_keep_reason",
        ),
        Index(
            "uq_housekeeping_keeps_active",
            "organization_id",
            "resource_type",
            "resource_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    def __repr__(self) -> str:
        return (
            f"<HousekeepingKeep(type={self.resource_type}, id={self.resource_id}, "
            f"reason={self.reason}, revoked={self.revoked_at is not None})>"
        )


class HousekeepingSnooze(Base):
    """One person's "remind me later" on one finding; nobody else's view changes."""

    __tablename__ = "housekeeping_snoozes"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    finding_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("housekeeping_findings.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    def __repr__(self) -> str:
        return f"<HousekeepingSnooze(user={self.user_id}, finding={self.finding_id})>"


class HousekeepingMute(Base):
    """One person's choice never to be reminded about one resource, by any rule.

    Keyed on the resource rather than a finding, so it outlives the nightly pass
    closing and reopening findings, and on the organization, since a person's own
    MCP connection is judged wherever they last used it. Nobody else's view changes. No foreign key to
    the resource, which may live in any of a dozen tables.
    """

    __tablename__ = "housekeeping_mutes"

    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    resource_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    resource_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<HousekeepingMute(user={self.user_id}, type={self.resource_type}, "
            f"id={self.resource_id})>"
        )


class HousekeepingReadDay(Base):
    """A UTC day somebody read a routine's or a watch's output, or searched a knowledge base.

    Written by the daily copy of last uses, one row for each day in its window with
    a use, so reading a routine costs no write; a search outside a run records its
    day as it happens. "Read every ~N days" is counted from these rows. No foreign
    key to the resource: the housekeeping pass removes the days of one that is gone.
    """

    __tablename__ = "housekeeping_read_days"
    __table_args__ = (
        CheckConstraint(
            "resource_type IN (" + ", ".join(f"'{kind}'" for kind in READ_DAY_TYPES) + ")",
            name="ck_housekeeping_read_day_type",
        ),
        Index(
            "ix_housekeeping_read_days_resource",
            "organization_id",
            "resource_type",
            "resource_id",
            "day",
        ),
    )

    resource_type: Mapped[str] = mapped_column(String(16), primary_key=True)
    resource_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<HousekeepingReadDay(type={self.resource_type}, id={self.resource_id}, day={self.day})>"


PLANNED_ACTION_TYPES = ("routine", "knowledge_base")
"""What the automatic pause acts on: a routine, or a knowledge base's scheduled syncs."""

PLANNED_ACTION_CLOSED_REASONS = (
    "kept",
    "used",
    "policy_off",
    "paused",
    "gone",
    "waiting",
    "resumed",
)
"""Why a planned pause ended without being carried out, or stopped being in effect.

`waiting` is a routine whose suggestion now waits behind its agent's: archiving the
agent pauses it anyway.
"""


class HousekeepingPlannedAction(Base):
    """A pause the organization's housekeeping policy announced, and what came of it.

    Opened when a matching suggestion is first seen while the policy is on, with a
    warning sent to whoever answers for the resource; carried out on `due_at` when
    the suggestion still holds. Once `done_at` is set it stays open while the
    resource is still paused since then, which is what lets its row say who paused
    it, and closes `resumed` when somebody switches it back on - the time the next
    pause is counted from. Only `is_active` is ever written: the policy never
    archives or deletes.
    """

    __tablename__ = "housekeeping_planned_actions"
    __table_args__ = (
        CheckConstraint(
            "resource_type IN (" + ", ".join(f"'{kind}'" for kind in PLANNED_ACTION_TYPES) + ")",
            name="ck_housekeeping_planned_action_type",
        ),
        CheckConstraint(
            "closed_reason IS NULL OR closed_reason IN ("
            + ", ".join(f"'{reason}'" for reason in PLANNED_ACTION_CLOSED_REASONS)
            + ")",
            name="ck_housekeeping_planned_action_closed_reason",
        ),
        Index(
            "uq_housekeeping_planned_actions_open",
            "organization_id",
            "resource_type",
            "resource_id",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
        Index(
            "ix_housekeeping_planned_actions_resource",
            "organization_id",
            "resource_type",
            "resource_id",
            "closed_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    rule: Mapped[str] = mapped_column(String(48), nullable=False)
    params: Mapped[dict[str, JsonValue]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    """The numbers the warning named, and for a knowledge base the sources it paused."""
    warned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)

    def __repr__(self) -> str:
        return (
            f"<HousekeepingPlannedAction(type={self.resource_type}, id={self.resource_id}, "
            f"done={self.done_at is not None}, closed={self.closed_reason})>"
        )
