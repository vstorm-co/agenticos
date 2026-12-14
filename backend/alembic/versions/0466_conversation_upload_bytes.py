"""Account for uploads that live only in a chat's container.

Revision ID: 0466_conversation_upload_bytes
Revises: 0465_single_file_limit
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0466_conversation_upload_bytes"
down_revision: str | None = "0465_single_file_limit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("container_upload_bytes", sa.BigInteger(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("conversations", "container_upload_bytes")
