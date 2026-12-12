"""Let a person choose never to be reminded about a resource.

`housekeeping_mutes` holds one row per person and resource, whatever rule flags
it, so the choice survives the nightly pass closing and reopening findings. It
goes with the person and with the organization.

Revision ID: 0450_housekeeping_mutes
Revises: 0449_routine_moved_with_agent
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0450_housekeeping_mutes"
down_revision: str | None = "0449_routine_moved_with_agent"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "housekeeping_mutes",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("housekeeping_mutes_user_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("housekeeping_mutes_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "user_id",
            "organization_id",
            "resource_type",
            "resource_id",
            name=op.f("housekeeping_mutes_pkey"),
        ),
    )
    op.create_index(
        op.f("housekeeping_mutes_organization_id_idx"), "housekeeping_mutes", ["organization_id"]
    )


def downgrade() -> None:
    op.drop_index(op.f("housekeeping_mutes_organization_id_idx"), table_name="housekeeping_mutes")
    op.drop_table("housekeeping_mutes")
