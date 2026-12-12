"""Keep the pictures a document's indexed text describes.

`rag_document_pictures` lists each picture whose description was indexed, with
where its bytes sit in file storage. The indexed text names a picture by the
row's id, and an agent opens it by that id. A row goes with its document
(`ON DELETE CASCADE`); the file is removed by the code that deletes the
document. Existing documents have no rows until they are indexed again.

Picture descriptions are now always kept, so the `cache_descriptions` switch is
gone from the image description settings. It never shipped in a release, but a
configuration stored while it existed would no longer load, so the key is taken
out of every stored configuration and override.

Downgrade drops the table; the stored files are left for the storage sweep, and
the removed switch reads as its default, off.

Revision ID: 0425_rag_document_pictures
Revises: 0424_rag_document_parse_pictures
Create Date: 2026-12-08
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0425_rag_document_pictures"
down_revision: str = "0424_rag_document_parse_pictures"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.create_table(
        "rag_document_pictures",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("rag_document_id", sa.UUID(), nullable=False),
        sa.Column("image_sha256", sa.CHAR(length=64), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("page_num", sa.Integer(), nullable=False),
        sa.Column("storage_path", sa.String(length=500), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["rag_document_id"],
            ["rag_documents.id"],
            name=op.f("rag_document_pictures_rag_document_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("rag_document_pictures_pkey")),
        sa.UniqueConstraint("rag_document_id", "image_sha256", name="uq_rag_document_pictures_sha"),
    )

    for table, column in (
        ("knowledge_bases", "ingestion_config"),
        ("rag_documents", "ingestion_config"),
        ("rag_documents", "ingestion_override"),
    ):
        op.execute(
            f"UPDATE {table} SET {column} = {column} #- '{{image_description,cache_descriptions}}' "
            f"WHERE {column} -> 'image_description' ? 'cache_descriptions'"
        )


def downgrade() -> None:
    op.drop_table("rag_document_pictures")
