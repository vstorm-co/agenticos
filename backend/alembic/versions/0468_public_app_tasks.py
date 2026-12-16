"""Opt-in actions on public Apps and anonymous task receipts."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0468_public_app_tasks"
down_revision: str | None = "0467_pending_embed_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("artifacts", sa.Column("public_execution", postgresql.JSONB(), nullable=True))
    op.add_column("workflow_runs", sa.Column("visitor_digest", sa.String(64), nullable=True))
    op.add_column("workflow_runs", sa.Column("visitor_hours", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("workflow_runs", "visitor_hours")
    op.drop_column("workflow_runs", "visitor_digest")
    op.drop_column("artifacts", "public_execution")
