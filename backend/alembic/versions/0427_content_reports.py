"""Reports of objectionable messages, member blocks and consent to AI processing.

`content_reports` holds a member's report of a message they can read, with an excerpt
kept for whoever decides it. `member_blocks` holds whom a member blocked, which hides
what that person writes from them. A new notification type, `content_reported`, tells
the holders of `members:manage`; the notification CHECKs are widened with it, and the
downgrade deletes its rows before narrowing them again.

`users.ai_processing_consented_at` records when a person agreed, in the phone app,
that their messages go to the organization's AI providers. Null for every existing
account: the phone app asks each of them once.

Revision ID: 0427_content_reports
Revises: 0426_rag_document_parse_dispatch
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0427_content_reports"
down_revision: str = "0426_rag_document_parse_dispatch"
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
    "'workflow_log_alert', 'mentioned', 'channel_binding_requested', 'channel_binding_decided'"
)
_AFTER = f"{_BEFORE}, 'content_reported'"
_CHECKS = (
    ("notifications", "ck_notifications_event_type"),
    ("notification_preferences", "ck_notification_preferences_event_type"),
)
_REPORTS = "content_reports"
_BLOCKS = "member_blocks"


def _write(values: str) -> None:
    for table, name in _CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"event_type IN ({values})")


def upgrade() -> None:
    uuid = postgresql.UUID(as_uuid=True)
    op.add_column(
        "users", sa.Column("ai_processing_consented_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_table(
        _REPORTS,
        sa.Column("id", uuid, nullable=False),
        sa.Column("organization_id", uuid, nullable=False),
        sa.Column("reporter_user_id", uuid, nullable=False),
        sa.Column("message_id", uuid, nullable=True),
        sa.Column("conversation_id", uuid, nullable=True),
        sa.Column("reported_user_id", uuid, nullable=True),
        sa.Column("agent_id", uuid, nullable=True),
        sa.Column("message_role", sa.String(length=16), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("blocked_author", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="open", nullable=False),
        sa.Column("resolved_by_user_id", uuid, nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "reason IN ('offensive', 'harassment', 'harmful', 'spam', 'other')",
            name=op.f("content_reports_ck_content_report_reason_check"),
        ),
        sa.CheckConstraint(
            "status IN ('open', 'dismissed', 'content_removed')",
            name=op.f("content_reports_ck_content_report_status_check"),
        ),
        sa.CheckConstraint(
            "message_role IN ('user', 'assistant')",
            name=op.f("content_reports_ck_content_report_role_check"),
        ),
        sa.CheckConstraint(
            "note IS NULL OR char_length(note) <= 1000",
            name=op.f("content_reports_ck_content_report_note_check"),
        ),
        sa.CheckConstraint(
            "(status = 'open') = (resolved_at IS NULL)",
            name=op.f("content_reports_ck_content_report_resolved_check"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("content_reports_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reporter_user_id"],
            ["users.id"],
            name=op.f("content_reports_reporter_user_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["messages.id"],
            name=op.f("content_reports_message_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("content_reports_conversation_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["reported_user_id"],
            ["users.id"],
            name=op.f("content_reports_reported_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agents.id"],
            name=op.f("content_reports_agent_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by_user_id"],
            ["users.id"],
            name=op.f("content_reports_resolved_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("content_reports_pkey")),
    )
    for column in ("organization_id", "reporter_user_id", "message_id", "conversation_id"):
        op.create_index(op.f(f"content_reports_{column}_idx"), _REPORTS, [column])
    op.create_index(op.f("content_reports_reported_user_id_idx"), _REPORTS, ["reported_user_id"])
    op.create_index(
        "ix_content_reports_org_status", _REPORTS, ["organization_id", "status", "created_at"]
    )
    op.create_table(
        _BLOCKS,
        sa.Column("id", uuid, nullable=False),
        sa.Column("organization_id", uuid, nullable=False),
        sa.Column("blocker_user_id", uuid, nullable=False),
        sa.Column("blocked_user_id", uuid, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "blocker_user_id <> blocked_user_id",
            name=op.f("member_blocks_ck_member_block_self_check"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("member_blocks_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["blocker_user_id"],
            ["users.id"],
            name=op.f("member_blocks_blocker_user_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["blocked_user_id"],
            ["users.id"],
            name=op.f("member_blocks_blocked_user_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("member_blocks_pkey")),
        sa.UniqueConstraint(
            "organization_id", "blocker_user_id", "blocked_user_id", name="uq_member_block"
        ),
    )
    op.create_index(op.f("member_blocks_blocker_user_id_idx"), _BLOCKS, ["blocker_user_id"])
    op.create_index(op.f("member_blocks_blocked_user_id_idx"), _BLOCKS, ["blocked_user_id"])
    _write(_AFTER)


def downgrade() -> None:
    for table, _name in _CHECKS:
        op.execute(f"DELETE FROM {table} WHERE event_type = 'content_reported'")
    _write(_BEFORE)
    op.drop_table(_BLOCKS)
    op.drop_table(_REPORTS)
    op.drop_column("users", "ai_processing_consented_at")
