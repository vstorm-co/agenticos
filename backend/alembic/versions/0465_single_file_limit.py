"""Allow administrators to lower the maximum size of a single upload.

Revision ID: 0465_single_file_limit
Revises: 0464_rag_model_calls
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0465_single_file_limit"
down_revision: str | None = "0464_rag_model_calls"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "deployment_settings", sa.Column("max_single_file_mb", sa.Integer(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("deployment_settings", "max_single_file_mb")
