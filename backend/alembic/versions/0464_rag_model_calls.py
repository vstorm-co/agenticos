"""Keep per-request RAG activity separately from billable spend.

Revision ID: 0464_rag_model_calls
Revises: 0463_file_storage_limits
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0464_rag_model_calls"
down_revision: str = "0463_file_storage_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rag_model_calls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=True),
        sa.Column("knowledge_base_id", sa.UUID(), nullable=True),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("operation", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("input_count", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("cost_usd", sa.Numeric(precision=44, scale=12), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("truncated", sa.Boolean(), nullable=False),
        sa.Column("payload", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["rag_documents.id"],
            name=op.f("rag_model_calls_document_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"],
            ["knowledge_bases.id"],
            name=op.f("rag_model_calls_knowledge_base_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("rag_model_calls_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["agent_runs.id"],
            name=op.f("rag_model_calls_run_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("rag_model_calls_pkey")),
    )
    op.create_index("ix_rag_calls_base", "rag_model_calls", ["knowledge_base_id"], unique=False)
    op.create_index("ix_rag_calls_document", "rag_model_calls", ["document_id"], unique=False)
    op.create_index(
        "ix_rag_calls_org_time",
        "rag_model_calls",
        ["organization_id", "started_at", "id"],
        unique=False,
    )
    op.create_index("ix_rag_calls_run", "rag_model_calls", ["run_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_rag_calls_run", table_name="rag_model_calls")
    op.drop_index("ix_rag_calls_org_time", table_name="rag_model_calls")
    op.drop_index("ix_rag_calls_document", table_name="rag_model_calls")
    op.drop_index("ix_rag_calls_base", table_name="rag_model_calls")
    op.drop_table("rag_model_calls")
