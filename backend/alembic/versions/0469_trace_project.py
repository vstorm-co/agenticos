"""Remember the project that received an agent run's trace."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0469_trace_project"
down_revision: str | None = "0467_pending_embed_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("logfire_project_url", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_runs", "logfire_project_url")
