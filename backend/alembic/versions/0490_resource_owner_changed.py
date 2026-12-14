"""Tell the new and the previous owner when something changes hands.

An agent, workflow, knowledge base, skill, dataset, routine or eval suite can now be
handed to another member. Its owners are told under a notification type of its own,
which joins the checks on `notifications` and `notification_preferences`; the
downgrade deletes its rows first. No other schema change: the owner columns exist.

Revision ID: 0490_resource_owner_changed
Revises: 0489_member_last_active
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0490_resource_owner_changed"
down_revision: str | Sequence[str] | None = "0489_member_last_active"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TYPES_BEFORE = (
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
    "'api_key_revocation', 'housekeeping_pause_planned', 'housekeeping_digest', "
    "'routine_moved_with_agent', 'content_reported', 'workflow_input_requested', "
    "'table_cells_review', 'memory_deadline_change', 'housekeeping_member_inactive'"
)
_TYPES_AFTER = f"{_TYPES_BEFORE}, 'resource_owner_changed'"
_CHECKS = (
    ("notifications", "ck_notifications_event_type"),
    ("notification_preferences", "ck_notification_preferences_event_type"),
)


def _write_checks(values: str) -> None:
    for table, name in _CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"event_type IN ({values})")


def upgrade() -> None:
    _write_checks(_TYPES_AFTER)


def downgrade() -> None:
    for table, _name in _CHECKS:
        op.execute(f"DELETE FROM {table} WHERE event_type = 'resource_owner_changed'")
    _write_checks(_TYPES_BEFORE)
