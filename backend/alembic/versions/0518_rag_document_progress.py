"""Store the latest milestone for a queued document index.

Existing documents have no milestone until a worker reports one.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0518_rag_document_progress"
down_revision = "0517_mcp_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "rag_documents",
        sa.Column("ingestion_progress", postgresql.JSONB(none_as_null=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("rag_documents", "ingestion_progress")
