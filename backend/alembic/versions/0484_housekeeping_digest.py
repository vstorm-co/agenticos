"""Add the weekly housekeeping digest to the notification types.

The digest's notification type joins the checks on `notifications` and
`notification_preferences`; the downgrade deletes its rows first.

Revision ID: 0484_housekeeping_digest
Revises: 0483_housekeeping_auto_pause
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0484_housekeeping_digest"
down_revision: str | None = "0483_housekeeping_auto_pause"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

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
    "'api_key_revocation', 'housekeeping_pause_planned'"
)
_AFTER = f"{_BEFORE}, 'housekeeping_digest'"
_CHECKS = (
    ("notifications", "ck_notifications_event_type"),
    ("notification_preferences", "ck_notification_preferences_event_type"),
)


def _write_checks(values: str) -> None:
    for table, name in _CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"event_type IN ({values})")


def upgrade() -> None:
    _write_checks(_AFTER)


def downgrade() -> None:
    for table, _name in _CHECKS:
        op.execute(f"DELETE FROM {table} WHERE event_type = 'housekeeping_digest'")
    _write_checks(_BEFORE)
