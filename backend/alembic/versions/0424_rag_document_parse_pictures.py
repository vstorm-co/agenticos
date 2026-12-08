"""Keep the pictures a preview parse found.

`rag_documents.parse_pictures` lists, for an upload parsed before indexing, every
picture the parser found: its page, where it is drawn, and what the model said
about it. Null for every other row, which is what every existing row has.

Downgrade drops the column; the preview then shows the chunks without pictures.

Revision ID: 0424_rag_document_parse_pictures
Revises: 0423_rag_document_parse_state
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0424_rag_document_parse_pictures"
down_revision: str = "0423_rag_document_parse_state"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "rag_documents",
        sa.Column("parse_pictures", postgresql.JSONB(none_as_null=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("rag_documents", "parse_pictures")
