"""Pin tables to the top of one's Tables home (#3900).

`table_pins` is one row per (person, table) with its position, shaped like
`agent_pins` for the same reason: a table is shared, and a pin is one reader's.

The downgrade drops the table, which loses only pins.

Revision ID: 0431_table_pins
Revises: 0430_tool_approval_plan
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0431_table_pins"
down_revision: str = "0430_tool_approval_plan"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.create_table(
        "table_pins",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("table_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("position >= 0", name=op.f("table_pins_position_check")),
        sa.ForeignKeyConstraint(
            ["table_id"],
            ["virtual_tables.id"],
            name=op.f("table_pins_table_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("table_pins_user_id_fkey"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", "table_id", name=op.f("table_pins_pkey")),
    )
    op.create_index(op.f("table_pins_table_id_idx"), "table_pins", ["table_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("table_pins_table_id_idx"), table_name="table_pins")
    op.drop_table("table_pins")
