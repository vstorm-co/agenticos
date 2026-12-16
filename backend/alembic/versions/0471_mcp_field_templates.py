"""Organization-owned personal MCP catalog templates.

Revision ID: 0471_mcp_field_templates
Revises: 0467_pending_embed_files
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0471_mcp_field_templates"
down_revision: str | None = "0467_pending_embed_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organizations", sa.Column("mcp_field_templates", postgresql.JSONB(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("organizations", "mcp_field_templates")
