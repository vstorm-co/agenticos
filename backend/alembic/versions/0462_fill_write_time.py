"""Stamp column fills when written, not when their transaction began.

Starting a fill stops another agent's running fill in the same transaction, and
both were stamped the same instant; the column's latest fill was then either of
them, so its status could show the stopped one and Stop could miss the running
one (#3959 review). Existing rows keep their stamps.

Revision ID: 0462_fill_write_time
Revises: 0461_schema_version_write_time
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0462_fill_write_time"
down_revision: str = "0461_schema_version_write_time"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "table_column_fills",
        "created_at",
        server_default=sa.text("clock_timestamp()"),
        existing_type=sa.DateTime(timezone=True),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "table_column_fills",
        "created_at",
        server_default=sa.text("now()"),
        existing_type=sa.DateTime(timezone=True),
        existing_nullable=False,
    )
