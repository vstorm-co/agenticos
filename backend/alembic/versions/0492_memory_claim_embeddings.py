"""Add per-organization embedding config and claim vectors for semantic recall.

`memory_claims` previously searched only by case-insensitive substring matching
over up to eight terms of length >= 3, which misses paraphrases, inflected forms
and short codes (such as `P1` or two-character abbreviations).

Two design choices are recorded here:

- **Opt-in per organization (`memory_embedding_configs`).** Mirrors
  `knowledge_bases` and `memory_inbox_rules`: an organization chooses its
  embedding provider, model, width and vault secret or service connection so no
  deployment-wide credential is billed silently. Organizations without a config
  keep exact lexical recall.
- **Variable-width `real[]` vectors (`memory_claim_embeddings`).** Different
  organizations can select models of different widths (up to 4000, matching
  `MAX_MEASURED_DIM`) and switch models without `ALTER TABLE`. At recall time,
  queries filter `(organization_id, model, dim)` in a materialized CTE before
  casting to pgvector `vector` for cosine distance, preventing cross-model
  dimension errors during live re-indexing.

Revision ID: 0492_memory_claim_embeddings
Revises: 0491_tool_call_ui_visibility
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0492_memory_claim_embeddings"
down_revision: str | None = "0491_tool_call_ui_visibility"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "memory_embedding_configs",
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("embedding_provider", sa.String(length=32), nullable=False),
        sa.Column("embedding_model", sa.String(length=128), nullable=False),
        sa.Column("embedding_dim", sa.Integer(), nullable=False),
        sa.Column("embedding_base_url", sa.String(length=2048), nullable=True),
        sa.Column("embedding_secret_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("embedding_endpoint_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "embedding_dim BETWEEN 1 AND 4000",
            name="ck_memory_embedding_configs_dim",
        ),
        sa.ForeignKeyConstraint(
            ["embedding_endpoint_id"],
            ["service_connections.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["embedding_secret_id"],
            ["organization_secrets.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("organization_id"),
    )
    op.create_index(
        op.f("memory_embedding_configs_embedding_endpoint_id_idx"),
        "memory_embedding_configs",
        ["embedding_endpoint_id"],
        unique=False,
    )

    op.create_table(
        "memory_claim_embeddings",
        sa.Column("claim_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("dim", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding", postgresql.ARRAY(sa.REAL()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("dim BETWEEN 1 AND 4000", name="ck_memory_claim_embeddings_dim"),
        sa.ForeignKeyConstraint(
            ["claim_id"],
            ["memory_claims.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("claim_id"),
    )
    op.create_index(
        "ix_memory_claim_embeddings_org_model",
        "memory_claim_embeddings",
        ["organization_id", "model", "dim", "claim_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_memory_claim_embeddings_org_model", table_name="memory_claim_embeddings")
    op.drop_table("memory_claim_embeddings")
    op.drop_index(
        op.f("memory_embedding_configs_embedding_endpoint_id_idx"),
        table_name="memory_embedding_configs",
    )
    op.drop_table("memory_embedding_configs")
