"""Knowledge housekeeping: spend linked to its sync, scheduled syncs, and search days.

`ingestion_spend.sync_log_id` names the connector sync a row of embedding spend
came from, and through its log the source and the knowledge base, so a base's
embedding cost can be attributed. Rows written before stay unlinked and are not
estimated. `sync_logs.scheduled` marks a run the schedule started; earlier runs
cannot be told apart from ones started by a command and stay unmarked, so a
source's schedule is judged only on runs from after this revision.
`housekeeping_read_days` also records the days a knowledge base was searched.

Revision ID: 0441_housekeeping_knowledge
Revises: 0440_housekeeping_routines
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0441_housekeeping_knowledge"
down_revision: str | None = "0440_housekeeping_routines"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sync_logs",
        sa.Column("scheduled", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "ingestion_spend",
        sa.Column("sync_log_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        op.f("ingestion_spend_sync_log_id_fkey"),
        "ingestion_spend",
        "sync_logs",
        ["sync_log_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_ingestion_spend_sync_log", "ingestion_spend", ["sync_log_id"])
    op.drop_constraint(
        op.f("housekeeping_read_days_ck_housekeeping_read_day_type_check"),
        "housekeeping_read_days",
        type_="check",
    )
    op.create_check_constraint(
        "ck_housekeeping_read_day_type",
        "housekeeping_read_days",
        "resource_type IN ('routine', 'watch', 'knowledge_base')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM housekeeping_read_days WHERE resource_type = 'knowledge_base'")
    op.drop_constraint(
        op.f("housekeeping_read_days_ck_housekeeping_read_day_type_check"),
        "housekeeping_read_days",
        type_="check",
    )
    op.create_check_constraint(
        "ck_housekeeping_read_day_type",
        "housekeeping_read_days",
        "resource_type IN ('routine', 'watch')",
    )
    op.drop_index("ix_ingestion_spend_sync_log", table_name="ingestion_spend")
    op.drop_constraint(
        op.f("ingestion_spend_sync_log_id_fkey"), "ingestion_spend", type_="foreignkey"
    )
    op.drop_column("ingestion_spend", "sync_log_id")
    op.drop_column("sync_logs", "scheduled")
