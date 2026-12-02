"""Let a skill be archived instead of only deleted.

An archived skill keeps its versions, forks, resources and history. It is
read-only, agents that bind it do not load it, and it is restored as it was.

Revision ID: 0410_skill_archive
Revises: 0407_knowledge_base_archive
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0410_skill_archive"
down_revision: str | None = "0407_knowledge_base_archive"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("skills", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("skills", "archived_at")
