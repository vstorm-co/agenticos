"""Housekeeping findings, keeps and snoozes, and when agents and workflows were archived.

The nightly housekeeping pass writes one open finding per resource and rule into
`housekeeping_findings`; a Keep in `housekeeping_keeps` hides every finding on a
resource for the organization, a snooze in `housekeeping_snoozes` hides one finding
from one person. `organizations.housekeeping_settings` holds the per-type
thresholds; null means the defaults.

"Archived for 180 days" needs the time of archiving, which agents and workflows
kept only in the audit log. The backfill takes the latest `agent.archived` /
`workflow.archived` entry of each row archived now and falls back to the
migration time where none exists, so such a row waits the full threshold rather
than being flagged on the first night.

Revision ID: 0436_housekeeping
Revises: 0435_knowledge_base_archive
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0436_housekeeping"
down_revision: str | None = "0435_knowledge_base_archive"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ARCHIVE_ACTIONS = {
    "agents": ("agent", "agent.archived"),
    "workflows": ("workflow", "workflow.archived"),
}


def upgrade() -> None:
    op.create_table(
        "housekeeping_findings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rule", sa.String(length=48), nullable=False),
        sa.Column("reason_key", sa.String(length=64), nullable=False),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("estimated_monthly_usd", sa.Numeric(precision=38, scale=6), nullable=True),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("evidence_as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("housekeeping_findings_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("housekeeping_findings_owner_user_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("housekeeping_findings_pkey")),
    )
    op.create_index(
        "uq_housekeeping_findings_open",
        "housekeeping_findings",
        ["organization_id", "resource_type", "resource_id", "rule"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.create_index(
        "ix_housekeeping_findings_listing",
        "housekeeping_findings",
        ["organization_id", "closed_at", "resource_type"],
    )
    op.create_index(
        op.f("housekeeping_findings_owner_user_id_idx"), "housekeeping_findings", ["owner_user_id"]
    )

    op.create_table(
        "housekeeping_keeps",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decided_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "reason IN ('seasonal', 'used_outside_platform', 'other')",
            name="ck_housekeeping_keep_reason",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("housekeeping_keeps_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by_user_id"],
            ["users.id"],
            name=op.f("housekeeping_keeps_decided_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_user_id"],
            ["users.id"],
            name=op.f("housekeeping_keeps_revoked_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("housekeeping_keeps_pkey")),
    )
    op.create_index(
        "uq_housekeeping_keeps_active",
        "housekeeping_keeps",
        ["organization_id", "resource_type", "resource_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_index(
        op.f("housekeeping_keeps_decided_by_user_id_idx"),
        "housekeeping_keeps",
        ["decided_by_user_id"],
    )
    op.create_index(
        op.f("housekeeping_keeps_revoked_by_user_id_idx"),
        "housekeeping_keeps",
        ["revoked_by_user_id"],
    )

    op.create_table(
        "housekeeping_snoozes",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("finding_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("until", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("housekeeping_snoozes_user_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["finding_id"],
            ["housekeeping_findings.id"],
            name=op.f("housekeeping_snoozes_finding_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("housekeeping_snoozes_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "finding_id", name=op.f("housekeeping_snoozes_pkey")),
    )
    op.create_index(
        op.f("housekeeping_snoozes_finding_id_idx"), "housekeeping_snoozes", ["finding_id"]
    )
    op.create_index(
        op.f("housekeeping_snoozes_organization_id_idx"),
        "housekeeping_snoozes",
        ["organization_id"],
    )

    op.add_column(
        "organizations",
        sa.Column("housekeeping_settings", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    bind = op.get_bind()
    for table, (target_type, action) in _ARCHIVE_ACTIONS.items():
        op.add_column(table, sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
        bind.execute(
            sa.text(
                f"UPDATE {table} AS resource SET archived_at = COALESCE("
                "(SELECT max(log.created_at) FROM app_admin_audit_logs log "
                "WHERE log.action = :action AND log.target_type = :target_type "
                "AND log.target_id = CAST(resource.id AS varchar)), now()) "
                "WHERE resource.status = 'archived'"
            ),
            {"action": action, "target_type": target_type},
        )


def downgrade() -> None:
    for table in _ARCHIVE_ACTIONS:
        op.drop_column(table, "archived_at")
    op.drop_column("organizations", "housekeeping_settings")
    op.drop_index(
        op.f("housekeeping_snoozes_organization_id_idx"), table_name="housekeeping_snoozes"
    )
    op.drop_index(op.f("housekeeping_snoozes_finding_id_idx"), table_name="housekeeping_snoozes")
    op.drop_table("housekeeping_snoozes")
    op.drop_index(
        op.f("housekeeping_keeps_revoked_by_user_id_idx"), table_name="housekeeping_keeps"
    )
    op.drop_index(
        op.f("housekeeping_keeps_decided_by_user_id_idx"), table_name="housekeeping_keeps"
    )
    op.drop_index("uq_housekeeping_keeps_active", table_name="housekeeping_keeps")
    op.drop_table("housekeeping_keeps")
    op.drop_index(
        op.f("housekeeping_findings_owner_user_id_idx"), table_name="housekeeping_findings"
    )
    op.drop_index("ix_housekeeping_findings_listing", table_name="housekeeping_findings")
    op.drop_index("uq_housekeeping_findings_open", table_name="housekeeping_findings")
    op.drop_table("housekeeping_findings")
