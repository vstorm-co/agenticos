"""Let housekeeping pause an unread routine or an unsearched base's syncs, when asked.

An organization that switches the policy on is warned a week ahead, and the pause
happens only if the suggestion still holds then. `housekeeping_planned_actions`
records each announced pause and what came of it. A sync source gets the
`paused_at` a routine already has, kept by the same kind of row trigger
(`app/db/routine_pause.py`), so a base's row can tell a pause the policy made from
a later one by hand. Sources already off get the migration time, as routines did.
The warning's notification type joins the checks on `notifications` and
`notification_preferences`; the downgrade deletes its rows first.

Revision ID: 0478_housekeeping_auto_pause
Revises: 0477_personal_mcp_tracking
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0478_housekeeping_auto_pause"
down_revision: str | None = "0477_personal_mcp_tracking"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SOURCE_FUNCTION = """
CREATE OR REPLACE FUNCTION agenticos_track_source_paused_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.is_active THEN
        NEW.paused_at := NULL;
    ELSIF TG_OP = 'INSERT' OR OLD.is_active THEN
        NEW.paused_at := now();
    END IF;
    RETURN NEW;
END
$$
"""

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
    "'workflow_log_alert', 'mentioned', 'channel_binding_requested', "
    "'channel_binding_decided', 'content_reported', 'workflow_input_requested', "
    "'table_cells_review', 'memory_deadline_change', "
    "'api_key_revocation'"
)
_AFTER = f"{_BEFORE}, 'housekeeping_pause_planned'"
_CHECKS = (
    ("notifications", "ck_notifications_event_type"),
    ("notification_preferences", "ck_notification_preferences_event_type"),
)


def _write_checks(values: str) -> None:
    for table, name in _CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"event_type IN ({values})")


def upgrade() -> None:
    op.create_table(
        "housekeeping_planned_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("resource_type", sa.String(32), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rule", sa.String(48), nullable=False),
        sa.Column(
            "params",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("warned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_reason", sa.String(16), nullable=True),
        sa.CheckConstraint(
            "resource_type IN ('routine', 'knowledge_base')",
            name="ck_housekeeping_planned_action_type",
        ),
        sa.CheckConstraint(
            "closed_reason IS NULL OR closed_reason IN "
            "('kept', 'used', 'policy_off', 'paused', 'gone', 'waiting', 'resumed')",
            name="ck_housekeeping_planned_action_closed_reason",
        ),
    )
    op.create_index(
        "uq_housekeeping_planned_actions_open",
        "housekeeping_planned_actions",
        ["organization_id", "resource_type", "resource_id"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.create_index(
        "ix_housekeeping_planned_actions_resource",
        "housekeeping_planned_actions",
        ["organization_id", "resource_type", "resource_id", "closed_at"],
    )
    op.add_column("sync_sources", sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(_SOURCE_FUNCTION)
    op.execute(
        "CREATE TRIGGER sync_sources_paused_at BEFORE INSERT OR UPDATE OF is_active "
        "ON sync_sources FOR EACH ROW EXECUTE FUNCTION agenticos_track_source_paused_at()"
    )
    op.execute("UPDATE sync_sources SET paused_at = now() WHERE NOT is_active")
    _write_checks(_AFTER)


def downgrade() -> None:
    for table, _name in _CHECKS:
        op.execute(f"DELETE FROM {table} WHERE event_type = 'housekeeping_pause_planned'")
    _write_checks(_BEFORE)
    op.execute("DROP TRIGGER IF EXISTS sync_sources_paused_at ON sync_sources")
    op.execute("DROP FUNCTION IF EXISTS agenticos_track_source_paused_at()")
    op.drop_column("sync_sources", "paused_at")
    op.drop_index("ix_housekeeping_planned_actions_resource", "housekeeping_planned_actions")
    op.drop_index("uq_housekeeping_planned_actions_open", "housekeeping_planned_actions")
    op.drop_table("housekeeping_planned_actions")
