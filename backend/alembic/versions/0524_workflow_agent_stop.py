"""A running workflow agent step can be asked to stop.

Revision ID: 0524_workflow_agent_stop
Revises: 0521_zalo_channel
Create Date: 2026-12-30

Numbered past 0522 and 0523, which open pull requests hold. Expand only: null for
every attempt nobody asked to stop, and older code never reads it.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0524_workflow_agent_stop"
down_revision: str | None = "0521_zalo_channel"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "node_attempts", sa.Column("stop_requested_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("node_attempts", "stop_requested_at")
