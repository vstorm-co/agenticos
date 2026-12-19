"""Fence a preview parse's settlement by the job that is running it.

`rag_documents.parse_dispatch` names the `parse-document` job a preview parse
is waiting on. A parse that is retried while its earlier job is still being
settled would otherwise let that job mark the new parse failed. Null for every
existing row; a parse started before this revision is settled by its own job,
which carries no dispatch, so it ends as lost and is parsed again.

Revision ID: 0426_rag_document_parse_dispatch
Revises: 0425_rag_document_pictures
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0426_rag_document_parse_dispatch"
down_revision: str = "0425_rag_document_pictures"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "rag_documents",
        sa.Column("parse_dispatch", postgresql.UUID(as_uuid=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("rag_documents", "parse_dispatch")
