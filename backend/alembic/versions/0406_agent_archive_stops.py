"""Record what archiving an agent turned off, so restoring it can turn each back on.

Archiving an agent used to change only its status: its routines kept firing until
a refused run disabled them, watches kept being read, eval suites kept running,
and a public widget came back online by itself when the agent was restored. The
archive now turns all of that off, and this table remembers exactly which items
it turned off - never one a person had already paused - so the agent's page can
offer to turn those, and only those, on again. Agents archived before this
revision have nothing recorded: what they stopped was never written down.

Revision ID: 0406_agent_archive_stops
Revises: 0404_resource_last_uses
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0406_agent_archive_stops"
down_revision: str | None = "0404_resource_last_uses"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_archive_stops",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "stopped_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('routine', 'watch', 'eval_suite', 'exposure', 'embed')",
            name="ck_agent_archive_stop_kind",
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agents.id"],
            name=op.f("agent_archive_stops_agent_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("agent_archive_stops_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("agent_archive_stops_pkey")),
        sa.UniqueConstraint("agent_id", "kind", "item_id", name="uq_agent_archive_stop_item"),
    )
    op.create_index(
        "ix_agent_archive_stops_agent", "agent_archive_stops", ["organization_id", "agent_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_agent_archive_stops_agent", table_name="agent_archive_stops")
    op.drop_table("agent_archive_stops")
