"""Warn about undescribed pictures and keep picture descriptions per document.

`rag_documents.ingestion_warnings` holds what did not go right in a document that
still indexed, as counts only (how many pictures the description model could not
describe). Null means nothing to report, which is what every existing row has.

`rag_image_descriptions` keeps what a model said about one picture of one
document, so retrying or reindexing that document does not pay for the same
pictures twice. A row is keyed by the picture's sha256, the model and a hash of
the prompt and settings, and goes with its document (`ON DELETE CASCADE`). It is
per document, not shared: a sync opens a new row for every run, and sharing
descriptions between documents would let one organization's picture text reach
another's.

Downgrade drops the cache table and the column; nothing else reads them.

Revision ID: 0418_rag_picture_warn_cache
Revises: 0413_merge_chat_embedding
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0418_rag_picture_warn_cache"
down_revision: str = "0413_merge_chat_embedding"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "rag_documents",
        sa.Column("ingestion_warnings", postgresql.JSONB(none_as_null=True), nullable=True),
    )
    op.create_table(
        "rag_image_descriptions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("rag_document_id", sa.UUID(), nullable=False),
        sa.Column("image_sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("model", sa.String(length=255), nullable=False),
        sa.Column("settings_hash", sa.CHAR(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["rag_document_id"],
            ["rag_documents.id"],
            name=op.f("rag_image_descriptions_rag_document_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("rag_image_descriptions_pkey")),
        sa.UniqueConstraint(
            "rag_document_id",
            "image_sha256",
            "model",
            "settings_hash",
            name="uq_rag_image_descriptions_key",
        ),
    )


def downgrade() -> None:
    op.drop_table("rag_image_descriptions")
    op.drop_column("rag_documents", "ingestion_warnings")
