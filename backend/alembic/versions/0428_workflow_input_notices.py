"""Allow the `workflow_input_requested` notification (#3938).

A workflow step waiting on a person - an approval, or a question its agent
asked - tells them in a notice of its own kind, which each person routes to
in-app, email, push or a chat apart from a workflow's other messages. Its event
type joins the checks on `notifications` and `notification_preferences`. The
downgrade deletes those rows first, since the narrower checks would refuse them.

Revision ID: 0428_workflow_input_notices
Revises: 0427_content_reports
Create Date: 2026-12-09
"""

from alembic import op

revision: str = "0428_workflow_input_notices"
down_revision: str = "0427_content_reports"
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
    "'content_reported'"
)
_AFTER = f"{_BEFORE}, 'workflow_input_requested'"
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
        op.execute(f"DELETE FROM {table} WHERE event_type = 'workflow_input_requested'")
    _write(_BEFORE)
