"""Let a knowledge base be archived instead of only deleted.

An archived base keeps its documents, files, vectors and sync sources. It is
read-only, skipped by agent runs and scheduled syncs, and restored as it was.

Revision ID: 0435_knowledge_base_archive
Revises: 0434_agent_archive_stops
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0435_knowledge_base_archive"
down_revision: str | None = "0434_agent_archive_stops"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "knowledge_bases", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("knowledge_bases", "archived_at")
