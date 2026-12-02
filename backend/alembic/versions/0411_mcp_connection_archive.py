"""Let an MCP connection be archived instead of only deleted.

An archived connection keeps its credential, tools and history. Nothing uses
it, its name stays taken, and a restore returns it to its previous state.

Revision ID: 0411_mcp_connection_archive
Revises: 0410_skill_archive
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0411_mcp_connection_archive"
down_revision: str | None = "0410_skill_archive"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "mcp_connections", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("mcp_connections", "archived_at")
