"""Automatic number columns for tables (#3900).

`virtual_table_counters` keeps, per table and automatic number column, the last
number given out, so a new record takes the next one and a deleted record's
number is never given again. Rows go with their table.

The downgrade drops the counters; a column of this type left in a schema would
then start again from 1, so the downgrade is refused while one exists.

Revision ID: 0435_table_number_counters
Revises: 0434_record_comments
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0435_table_number_counters"
down_revision: str = "0434_record_comments"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.create_table(
        "virtual_table_counters",
        sa.Column("table_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("column_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("last_value", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("last_value >= 1", name=op.f("virtual_table_counters_last_value_check")),
        sa.ForeignKeyConstraint(
            ["table_id"],
            ["virtual_tables.id"],
            name=op.f("virtual_table_counters_table_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("table_id", "column_id", name=op.f("virtual_table_counters_pkey")),
    )


def downgrade() -> None:
    in_use = op.get_bind().execute(
        sa.text(
            "SELECT 1 FROM virtual_table_schema_versions "
            'WHERE columns @> \'[{"type": "autonumber"}]\'::jsonb LIMIT 1'
        )
    )
    if in_use.first() is not None:
        # Every version counts, not only the current one: a table's history is read
        # with its own schema, which code before this revision cannot parse.
        raise RuntimeError(
            "A table has or had an automatic number column, and its history keeps it; "
            "delete that table before downgrading below 0435_table_number_counters"
        )
    op.drop_table("virtual_table_counters")
