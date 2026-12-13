"""Outcomes reported for a run after it ended (#3959).

A new table only: no existing row changes.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0446_run_outcome_reports"
down_revision: str = "0445_manual_shared_memory_notes"
branch_labels: None = None
depends_on: None = None

_TABLE = "run_outcome_reports"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("label", sa.String(length=60), nullable=False),
        sa.Column("verdict", sa.String(length=8), nullable=False),
        sa.Column("value", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("reported_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "observed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "verdict IN ('good', 'bad', 'neutral')", name=op.f("run_outcome_reports_verdict_check")
        ),
        sa.CheckConstraint(
            "source IN ('api', 'tool')", name=op.f("run_outcome_reports_source_check")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("run_outcome_reports_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["agent_runs.id"],
            name=op.f("run_outcome_reports_run_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agents.id"],
            name=op.f("run_outcome_reports_agent_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reported_by_user_id"],
            ["users.id"],
            name=op.f("run_outcome_reports_reported_by_user_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("run_outcome_reports_pkey")),
        sa.UniqueConstraint("run_id", "label", name=op.f("run_outcome_reports_run_id_key")),
    )
    op.create_index(op.f("run_outcome_reports_organization_id_idx"), _TABLE, ["organization_id"])
    op.create_index(op.f("run_outcome_reports_agent_id_idx"), _TABLE, ["agent_id"])
    op.create_index(
        op.f("run_outcome_reports_reported_by_user_id_idx"), _TABLE, ["reported_by_user_id"]
    )


def downgrade() -> None:
    op.drop_table(_TABLE)
