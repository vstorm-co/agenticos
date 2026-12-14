"""Count a table's filled cells by when each was taken; stop an import whose target changed.

A table's fills work on at most 2,000 cells a day. The limit summed the cells
settled by fills started in the last 24 hours, read before the model was called:
two columns of one table could both pass the last free place, and a long fill's
cells left the window by the fill's start rather than their own. Each cell a
fill takes is now one row here, written before the model call under a lock per
table, and counted by its own time.

An import read the table's columns afresh for every window and skipped one
archived meanwhile, so its values were dropped while the row counted as written.
`targets` keeps each mapped column's type from the start, and an import whose
target was archived, removed or retyped stops with the reason `changed`.

Revision ID: 0457_tables_review_guards
Revises: 0456_table_imports
Create Date: 2026-12-12
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0457_tables_review_guards"
down_revision: str = "0456_table_imports"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.create_table(
        "table_fill_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("table_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            name="table_fill_attempts_org_table_fkey",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("table_fill_attempts_pkey")),
    )
    op.create_index(
        "table_fill_attempts_table_idx",
        "table_fill_attempts",
        ["table_id", "created_at"],
        unique=False,
    )
    op.add_column(
        "table_imports",
        sa.Column(
            "targets",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.drop_constraint(op.f("table_imports_stop_reason_check"), "table_imports", type_="check")
    op.create_check_constraint(
        op.f("table_imports_stop_reason_check"),
        "table_imports",
        "stop_reason IS NULL OR stop_reason IN "
        "('asked', 'limit', 'access', 'unreadable', 'expired', 'failed', 'changed')",
    )


def downgrade() -> None:
    op.execute("UPDATE table_imports SET stop_reason = 'failed' WHERE stop_reason = 'changed'")
    op.drop_constraint(op.f("table_imports_stop_reason_check"), "table_imports", type_="check")
    op.create_check_constraint(
        op.f("table_imports_stop_reason_check"),
        "table_imports",
        "stop_reason IS NULL OR stop_reason IN "
        "('asked', 'limit', 'access', 'unreadable', 'expired', 'failed')",
    )
    op.drop_column("table_imports", "targets")
    op.drop_index("table_fill_attempts_table_idx", table_name="table_fill_attempts")
    op.drop_table("table_fill_attempts")
