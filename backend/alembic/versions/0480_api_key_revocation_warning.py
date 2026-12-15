"""Warn before an unused API key is revoked by its organization's policy.

An organization may revoke keys unused for a number of days. A key's owner is
warned a week ahead, once: `api_keys.auto_revoke_warned_at` records that warning,
and the `api_key_revocation` notification joins the checks on `notifications`
and `notification_preferences`. The downgrade deletes those rows first, since
the narrower checks would refuse them.

Revision ID: 0480_api_key_revocation_warning
Revises: 0479_channel_bot_deactivated_at
Create Date: 2026-12-07
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0480_api_key_revocation_warning"
down_revision: str = "0479_channel_bot_deactivated_at"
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
    "'workflow_log_alert', 'mentioned', 'channel_binding_requested', "
    "'channel_binding_decided', 'content_reported', 'workflow_input_requested', "
    "'table_cells_review', 'memory_deadline_change'"
)
_AFTER = f"{_BEFORE}, 'api_key_revocation'"
_CHECKS = (
    ("notifications", "ck_notifications_event_type"),
    ("notification_preferences", "ck_notification_preferences_event_type"),
)


def _write(values: str) -> None:
    for table, name in _CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"event_type IN ({values})")


def upgrade() -> None:
    op.add_column(
        "api_keys",
        sa.Column("auto_revoke_warned_at", sa.DateTime(timezone=True), nullable=True),
    )
    _write(_AFTER)


def downgrade() -> None:
    for table, _name in _CHECKS:
        op.execute(f"DELETE FROM {table} WHERE event_type = 'api_key_revocation'")
    _write(_BEFORE)
    op.drop_column("api_keys", "auto_revoke_warned_at")
