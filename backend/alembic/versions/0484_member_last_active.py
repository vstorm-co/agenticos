"""Record when each member was last active in an organization.

Housekeeping suggests reviewing a member who stopped acting here. The time is
stamped going forward by console requests, keys the member issued and their linked
chat account; this revision backfills it from the evidence already stored:

- the member's latest session use, excluding impersonated sessions. A session
  names no organization, so it counts towards every one the person belongs to,
  which errs towards "active" and never flags anybody wrongly;
- the latest use of a key they issued in that organization, excluding the keys the
  platform mints for runs and the in-app assistant;
- the latest message their linked chat account sent to a bot of that organization.

The greatest of those, never before the member joined. With no evidence at all the
baseline is the upgrade itself, so such a member is judged only once the
threshold has passed from now.

The suggestion is told to those who manage members under a notification type of its
own, which joins the checks on `notifications` and `notification_preferences`; the
downgrade deletes its rows first.

Revision ID: 0484_member_last_active
Revises: 0482_housekeeping_detail_indexes
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0484_member_last_active"
down_revision: str | Sequence[str] | None = "0482_housekeeping_detail_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BACKFILL = """
UPDATE organization_members AS m
SET last_active_at = CASE
    WHEN evidence.seen IS NULL THEN now()
    ELSE GREATEST(evidence.seen, m.joined_at)
END
FROM (
    SELECT
        om.id,
        GREATEST(
            (
                SELECT max(s.last_used_at)
                FROM sessions AS s
                WHERE s.user_id = om.user_id AND s.impersonator_user_id IS NULL
            ),
            (
                SELECT max(k.last_used_at)
                FROM api_keys AS k
                WHERE k.user_id = om.user_id
                  AND k.organization_id = om.organization_id
                  AND NOT k.internal
            ),
            (
                SELECT max(cs.last_message_at)
                FROM channel_sessions AS cs
                JOIN channel_identities AS ci ON ci.id = cs.identity_id
                JOIN channel_bots AS b ON b.id = cs.bot_id
                WHERE ci.user_id = om.user_id AND b.organization_id = om.organization_id
            )
        ) AS seen
    FROM organization_members AS om
) AS evidence
WHERE evidence.id = m.id
"""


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
    "'table_cells_review', 'memory_deadline_change'"
)
_TYPES_AFTER = f"{_TYPES_BEFORE}, 'housekeeping_member_inactive'"
_CHECKS = (
    ("notifications", "ck_notifications_event_type"),
    ("notification_preferences", "ck_notification_preferences_event_type"),
)


def _write_checks(values: str) -> None:
    for table, name in _CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"event_type IN ({values})")


def upgrade() -> None:
    op.add_column(
        "organization_members",
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(_BACKFILL)
    _write_checks(_TYPES_AFTER)


def downgrade() -> None:
    for table, _name in _CHECKS:
        op.execute(f"DELETE FROM {table} WHERE event_type = 'housekeeping_member_inactive'")
    _write_checks(_TYPES_BEFORE)
    op.drop_column("organization_members", "last_active_at")
