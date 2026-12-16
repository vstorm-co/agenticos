"""Keep internal App filing preferences and a task's confirmed destination snapshot.

An edit to the App cannot redirect an existing upload. Null on both tables
preserves the manual picker and layout for all existing tasks and Apps.

Revision ID: 0470_app_project_filing
Revises: 0467_pending_embed_files
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0470_app_project_filing"
down_revision: str | None = "0467_pending_embed_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("artifacts", sa.Column("task_destinations", postgresql.JSONB(), nullable=True))
    op.add_column("app_tasks", sa.Column("filing", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("app_tasks", "filing")
    op.drop_column("artifacts", "task_destinations")
