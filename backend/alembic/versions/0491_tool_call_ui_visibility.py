"""Record how an agent's author hid each tool call from the people using the agent.

Revision ID: 0491_tool_call_ui_visibility
Revises: 0467_pending_embed_files
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0491_tool_call_ui_visibility"
down_revision: str | None = "0467_pending_embed_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tool_calls", sa.Column("ui_visibility", sa.String(8), nullable=True))


def downgrade() -> None:
    op.drop_column("tool_calls", "ui_visibility")
