"""Routine housekeeping: read days and answer fingerprints.

`housekeeping_read_days` holds one row per day somebody read a routine's or a
watch's output; the nightly pass writes it from `resource_last_uses`, so the read
path stays write-free. `agent_runs.answer_fingerprint` is a sha256 of a routine
run's final answer, compared to spot a routine that keeps answering the same.

No backfill: fingerprints and read days start with the first runs and the first
nightly pass after the upgrade. The upgrade records that instant in
`usage_aggregations`, so "read every ~N days" divides only by the days recorded.

Revision ID: 0426_housekeeping_routines
Revises: 0425_archive_stop_task
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0426_housekeeping_routines"
down_revision: str | None = "0425_archive_stop_task"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "housekeeping_read_days",
        sa.Column("resource_type", sa.String(length=16), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.CheckConstraint(
            "resource_type IN ('routine', 'watch')", name="ck_housekeeping_read_day_type"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("housekeeping_read_days_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "resource_type", "resource_id", "day", name=op.f("housekeeping_read_days_pkey")
        ),
    )
    op.create_index(
        "ix_housekeeping_read_days_resource",
        "housekeeping_read_days",
        ["organization_id", "resource_type", "resource_id", "day"],
    )
    op.add_column(
        "agent_runs", sa.Column("answer_fingerprint", sa.String(length=64), nullable=True)
    )
    op.execute(
        "INSERT INTO usage_aggregations (name, aggregated_through) "
        "VALUES ('housekeeping_read_days_started', now()) "
        "ON CONFLICT (name) DO NOTHING"
    )


def downgrade() -> None:
    op.execute("DELETE FROM usage_aggregations WHERE name = 'housekeeping_read_days_started'")
    op.drop_column("agent_runs", "answer_fingerprint")
    op.drop_index("ix_housekeeping_read_days_resource", table_name="housekeeping_read_days")
    op.drop_table("housekeeping_read_days")
