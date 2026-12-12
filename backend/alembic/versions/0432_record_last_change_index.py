"""Index each table's records by when they last changed, for the Tables home.

The Tables home lists tables by their latest change, a record write included,
and names who made it. Both read the newest `COALESCE(updated_at, created_at)`
of a table's records; with this index that is one index probe per table rather
than a read of all its records.

Not `CONCURRENTLY`, for the reason `0252_index_rag_parent_doc_id` gives: every
pending revision runs in one transaction, so writes to the records wait for the
build until the upgrade commits.

Revision ID: 0432_record_last_change_index
Revises: 0430_tool_approval_plan
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0432_record_last_change_index"
down_revision: str | Sequence[str] | None = "0430_tool_approval_plan"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "virtual_table_records_table_changed_idx",
        "virtual_table_records",
        ["table_id", sa.text("COALESCE(updated_at, created_at) DESC")],
    )


def downgrade() -> None:
    op.drop_index("virtual_table_records_table_changed_idx", table_name="virtual_table_records")
