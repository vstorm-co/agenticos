"""Stamp schema versions and record history when written, not when their transaction began.

A conversion that began before an edit but took the table's lock after it was stamped
earlier than the edit, so restoring the edit's revision skipped the type it had then
(#3959 review). Existing rows keep their stamps.

Revision ID: 0461_schema_version_write_time
Revises: 0460_fill_stop_failed
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0461_schema_version_write_time"
down_revision: str = "0460_fill_stop_failed"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_TABLES = ("virtual_table_schema_versions", "virtual_table_record_history")


def upgrade() -> None:
    for table in _TABLES:
        op.alter_column(
            table,
            "created_at",
            server_default=sa.text("clock_timestamp()"),
            existing_type=sa.DateTime(timezone=True),
            existing_nullable=False,
        )


def downgrade() -> None:
    for table in _TABLES:
        op.alter_column(
            table,
            "created_at",
            server_default=sa.text("now()"),
            existing_type=sa.DateTime(timezone=True),
            existing_nullable=False,
        )
