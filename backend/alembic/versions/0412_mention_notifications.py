"""Allow the `mentioned` notification (#3746).

A member named with `@` in a chat they can open is told in a notice that opens
the chat at that message. Its event type joins the checks on `notifications`
and `notification_preferences`. The downgrade deletes those rows first, since
the narrower checks would refuse them.

Revision ID: 0412_mention_notifications
Revises: 0411_conversation_work_status
Create Date: 2026-12-04
"""

from sqlalchemy.sql.elements import conv

from alembic import op

revision: str = "0412_mention_notifications"
down_revision: str = "0411_conversation_work_status"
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
    "'workflow_log_alert'"
)
_AFTER = f"{_BEFORE}, 'mentioned'"
_CHECKS = (
    ("notifications", "ck_notifications_event_type"),
    ("notification_preferences", "ck_notification_preferences_event_type"),
)


def _write(values: str) -> None:
    for table, name in _CHECKS:
        # A preview deployment may already have the memory branch installed.
        constraint = (
            op.get_context().dialect.identifier_preparer.truncate_and_render_constraint_name(
                conv(f"{table}_{name}_check")
            )
        )
        op.execute(
            f"""
            DO $$
            DECLARE has_memory boolean;
            BEGIN
                SELECT strpos(pg_get_constraintdef(oid), quote_literal('memory_deadline_change')) > 0
                  INTO STRICT has_memory
                  FROM pg_constraint
                 WHERE conrelid = '{table}'::regclass AND conname = '{constraint}';
                ALTER TABLE {table} DROP CONSTRAINT {constraint};
                IF has_memory THEN
                    ALTER TABLE {table} ADD CONSTRAINT {constraint}
                        CHECK (event_type IN ({values}, 'memory_deadline_change')) NOT VALID;
                ELSE
                    ALTER TABLE {table} ADD CONSTRAINT {constraint}
                        CHECK (event_type IN ({values})) NOT VALID;
                END IF;
            END $$;
            """
        )


def upgrade() -> None:
    _write(_AFTER)


def downgrade() -> None:
    for table, _name in _CHECKS:
        op.execute(f"DELETE FROM {table} WHERE event_type = 'mentioned'")
    _write(_BEFORE)
