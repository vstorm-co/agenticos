"""Store the status a person sets by hand: Focus or Away (#3902).

The console shows each member's state: Available, Focus, Away or Offline. Online
or not lives in Redis and expires on its own; a status set by hand has to outlast
a closed laptop, so it is a row. `user_statuses` holds at most one per person per
organization, keyed on both, because the same person can be heads-down in one
organization and free in another - the reason `dashboard_layouts` is keyed the
same way.

Every status ends (`until` is required). A row whose end has passed is not read,
and the next status overwrites it, so no job sweeps the table. The state is
checked to be `focus` or `away`: Available and Offline are computed, never stored.

The downgrade drops the table, which loses only statuses that would have ended
within 30 days anyway.

Revision ID: 0427_user_statuses
Revises: 0426_rag_document_parse_dispatch
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0427_user_statuses"
down_revision: str = "0426_rag_document_parse_dispatch"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.create_table(
        "user_statuses",
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("text", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("state IN ('focus', 'away')", name="user_statuses_state_check"),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="user_statuses_organization_id_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="user_statuses_user_id_fkey", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("organization_id", "user_id", name="user_statuses_pkey"),
    )
    op.create_index("user_statuses_user_id_idx", "user_statuses", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index("user_statuses_user_id_idx", table_name="user_statuses")
    op.drop_table("user_statuses")
