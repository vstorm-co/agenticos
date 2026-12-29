"""Allow the `rule_consent_requested` notification.

Somebody who may not consent to a tool rule asks those who may. Its event type joins the
checks on `notifications` and `notification_preferences`. The downgrade deletes those rows
first, since the narrower checks would refuse them.

Revision ID: 0522_rule_consent_requests
Revises: 0521_workflow_approval_by_rule
Create Date: 2026-12-29
"""

from alembic import op

revision: str = "0522_rule_consent_requests"
down_revision: str = "0521_workflow_approval_by_rule"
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
    "'content_reported', 'workflow_input_requested', 'table_cells_review', "
    "'memory_deadline_change'"
)
_AFTER = f"{_BEFORE}, 'rule_consent_requested'"
_CHECKS = (
    ("notifications", "ck_notifications_event_type"),
    ("notification_preferences", "ck_notification_preferences_event_type"),
)


def _write(values: str) -> None:
    for table, name in _CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"event_type IN ({values})")


def upgrade() -> None:
    _write(_AFTER)


def downgrade() -> None:
    for table, _name in _CHECKS:
        op.execute(f"DELETE FROM {table} WHERE event_type = 'rule_consent_requested'")
    _write(_BEFORE)
