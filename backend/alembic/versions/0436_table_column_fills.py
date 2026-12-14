"""Agent-filled table columns (#3900).

`virtual_table_records.cell_meta` holds, per column id, where an agent-filled cell
came from: the fill and run, its sources, and whether it needs a person's look.
Null for every existing record, which reads as no filled cells.

`table_column_fills` is one fill of one column: the record ids still queued, the
counts so far, the cost and why it stopped. One fill a column runs at a time.

A new notification type, `table_cells_review`, tells the member a fill runs as that
it left cells to review; the notification CHECKs are widened with it, and the
downgrade deletes its rows before narrowing them again.

Revision ID: 0436_table_column_fills
Revises: 0435_table_number_counters
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0436_table_column_fills"
down_revision: str = "0435_table_number_counters"
branch_labels: None = None
depends_on: None = None

_BEFORE = (
    "'budget_exceeded', 'approval_requested', 'run_completed', 'run_failed', "
    "'ingestion_completed', 'ingestion_failed', 'usage_report', "
    "'agent_usage_report', 'security_event', 'configuration_changed', "
    "'announcement', 'artifact_version_published', 'resource_shared', "
    "'budget_warning', 'mcp_server_down', 'mcp_server_recovered', "
    "'background_task_paused', 'eval_suite_failed', 'promotion_overridden', "
    "'shared_change_applied', 'workflow_notification', "
    "'artifact_owner_changed', 'artifact_share_requested', "
    "'capability_requested', 'suggestion', 'finding', 'improvement_finished', "
    "'eval_suite_reevaluated', 'eval_run_finished', 'case_generation_finished', "
    "'workflow_log_alert', 'mentioned', 'channel_binding_requested', 'channel_binding_decided', "
    "'content_reported', 'workflow_input_requested'"
)
_AFTER = f"{_BEFORE}, 'table_cells_review'"
_CHECKS = (
    ("notifications", "ck_notifications_event_type"),
    ("notification_preferences", "ck_notification_preferences_event_type"),
)
_FILLS = "table_column_fills"


def _write(values: str) -> None:
    for table, name in _CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"event_type IN ({values})")


def upgrade() -> None:
    op.add_column(
        "virtual_table_records",
        sa.Column("cell_meta", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_table(
        _FILLS,
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("table_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("column_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("runs_as_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("started_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("refill", sa.Boolean(), nullable=False),
        sa.Column("refill_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("stop_reason", sa.String(length=16), nullable=True),
        sa.Column("pending", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("filled", sa.Integer(), nullable=False),
        sa.Column("review", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("skipped", sa.Integer(), nullable=False),
        sa.Column(
            "cost_usd", sa.Numeric(precision=12, scale=6), server_default="0", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('running', 'done', 'stopped')", name=op.f("table_column_fills_state_check")
        ),
        sa.CheckConstraint(
            "stop_reason IS NULL OR stop_reason IN ('asked', 'budget', 'limit', 'access', 'changed')",
            name=op.f("table_column_fills_stop_reason_check"),
        ),
        sa.CheckConstraint(
            "trigger IN ('manual', 'added', 'changed')",
            name=op.f("table_column_fills_trigger_check"),
        ),
        sa.CheckConstraint(
            "total >= 0 AND filled >= 0 AND review >= 0 AND failed >= 0 AND skipped >= 0",
            name=op.f("table_column_fills_counts_check"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("table_column_fills_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            name="table_column_fills_org_table_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["runs_as_user_id"],
            ["users.id"],
            name=op.f("table_column_fills_runs_as_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["started_by"],
            ["users.id"],
            name=op.f("table_column_fills_started_by_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("table_column_fills_pkey")),
    )
    op.create_index(
        "table_column_fills_column_idx", _FILLS, ["table_id", "column_id", "created_at"]
    )
    op.create_index(
        "uq_table_column_fills_running",
        _FILLS,
        ["column_id"],
        unique=True,
        postgresql_where=sa.text("state = 'running'"),
    )
    _write(_AFTER)


def downgrade() -> None:
    for table, _name in _CHECKS:
        op.execute(f"DELETE FROM {table} WHERE event_type = 'table_cells_review'")
    _write(_BEFORE)
    op.drop_table(_FILLS)
    op.drop_column("virtual_table_records", "cell_meta")
