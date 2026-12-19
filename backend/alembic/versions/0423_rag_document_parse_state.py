"""Record where a stored original's preview parse is.

`rag_documents.parse_state` is `parsing`, `parsed` or `failed` for an upload
somebody asked to parse before indexing, and null for every other row, which is
what every existing row has. The parse itself is the parsed-text snapshot the
row already points at (`parsed_content_path`).

Downgrade drops the column; a preview in flight finishes without a state to
write, and its snapshot stays readable.

Revision ID: 0423_rag_document_parse_state
Revises: 0422_rag_picture_warn_cache
Create Date: 2026-12-08
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0423_rag_document_parse_state"
down_revision: str = "0422_rag_picture_warn_cache"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column("rag_documents", sa.Column("parse_state", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("rag_documents", "parse_state")
