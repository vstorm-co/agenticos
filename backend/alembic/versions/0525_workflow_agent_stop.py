"""A running workflow agent step can be asked to stop.

Revision ID: 0525_workflow_agent_stop
Revises: 0524_watch_check_found_nothing
Create Date: 2026-12-30

Expand only: null for every attempt nobody asked to stop, and older code never
reads it.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0525_workflow_agent_stop"
down_revision: str | None = "0524_watch_check_found_nothing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "node_attempts", sa.Column("stop_requested_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("node_attempts", "stop_requested_at")
