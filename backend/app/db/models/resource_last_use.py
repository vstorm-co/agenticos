"""When each resource was last used, kept apart from the resource's own row.

The suggestion engine asks "unused for how long" of agents, skills, knowledge
bases, MCP connections, channel bots, routines and watches. The evidence lives in
rows that run retention deletes (`agent_runs`, `tool_calls`, `knowledge_searches`
and the rest), so the latest use of each is copied here, where it outlives them.

A table of its own rather than a column on each resource: a resource's
`updated_at` moves on every update of its row, and the console reads that as
"edited".
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

RESOURCE_TYPES = (
    "agent",
    "skill",
    "knowledge_base",
    "mcp_connection",
    "channel_bot",
    "routine",
    "watch",
)
"""What a row can be about; the check below and the aggregation name each one."""


class ResourceLastUse(Base):
    """The latest use of one resource, and who made it when a person did.

    No foreign key to the resource, which may be any of seven tables: a row whose
    resource is gone is removed by the same daily job that writes them.
    `tracked_since` is when this deployment started recording uses of it, the
    baseline for a resource with none.
    """

    __tablename__ = "resource_last_uses"
    __table_args__ = (
        CheckConstraint(
            "resource_type IN (" + ", ".join(f"'{kind}'" for kind in RESOURCE_TYPES) + ")",
            name="ck_resource_last_use_type",
        ),
        Index("ix_resource_last_uses_recency", "organization_id", "resource_type", "last_used_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    resource_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    resource_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    tracked_since: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<ResourceLastUse(type={self.resource_type}, id={self.resource_id}, "
            f"at={self.last_used_at})>"
        )


LAST_USE_AGGREGATION = "resource_last_uses"
"""The `usage_aggregations` row the daily last-use copy keeps its watermark in."""

TRACKING_STARTED = "resource_last_uses_tracking_started"
"""The `usage_aggregations` row holding when this deployment began recording uses.

Nothing older is known, so "unused since" never reaches further back than this -
for a resource the migration could not give a row of its own."""

PERSONAL_MCP_TRACKING_STARTED = "personal_mcp_calls_tracking_started"
"""The `usage_aggregations` row holding when calls began to be recorded against a
person's own MCP connection, which is later than `TRACKING_STARTED`: before it, a
personal connection's calls named no connection at all."""


class UsageAggregation(Base):
    """Up to when a daily aggregation has copied everything, so a missed day loses nothing.

    The next run reads from this instant, less a margin for rows written late,
    rather than from a fixed number of days back.
    """

    __tablename__ = "usage_aggregations"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    aggregated_through: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    def __repr__(self) -> str:
        return f"<UsageAggregation(name={self.name}, through={self.aggregated_through})>"
