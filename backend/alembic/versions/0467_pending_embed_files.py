"""Track pending hosted page files independently of member attachments.

Revision ID: 0467_pending_embed_files
Revises: 0466_conversation_upload_bytes
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0467_pending_embed_files"
down_revision: str | None = "0466_conversation_upload_bytes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("chat_files", sa.Column("source_embed_id", sa.UUID(), nullable=True))
    op.create_index(
        "ix_chat_files_pending_embed",
        "chat_files",
        ["source_embed_id", "created_at"],
        postgresql_where=sa.text("source_embed_id IS NOT NULL AND message_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_chat_files_pending_embed", table_name="chat_files")
    op.drop_column("chat_files", "source_embed_id")
