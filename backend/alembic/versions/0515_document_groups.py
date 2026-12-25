"""Store which files of a knowledge base are editions of one document.

A base that keeps every edition of a document returned the same page several
times over, old text beside new. Which files belong together, and in which
order, is stored rather than read from file names on every search: people save
"doc_1" and then "doc_1_final", and a stray file with the right name would hide
the right one.

Everything starts empty, so an upgraded deployment searches as it did before
until somebody groups files. The downgrade drops the groups and with them the
order people gave their files; the files and their chunks stay.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0515_document_groups"
down_revision = "0514_skill_github_sources"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rag_document_groups",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("knowledge_base_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("rag_document_groups_pkey")),
        sa.ForeignKeyConstraint(
            ["knowledge_base_id"],
            ["knowledge_bases.id"],
            name=op.f("rag_document_groups_knowledge_base_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "knowledge_base_id",
            "name",
            name=op.f("rag_document_groups_knowledge_base_id_name_key"),
            deferrable=True,
            initially="IMMEDIATE",
        ),
    )
    op.add_column("rag_documents", sa.Column("document_group_id", sa.UUID(), nullable=True))
    op.add_column("rag_documents", sa.Column("edition_label", sa.String(64), nullable=True))
    op.add_column("rag_documents", sa.Column("edition_position", sa.Integer(), nullable=True))
    op.add_column("rag_documents", sa.Column("edition_decided_by", sa.String(16), nullable=True))
    op.add_column(
        "rag_documents",
        sa.Column(
            "edition_is_duplicate", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.create_foreign_key(
        op.f("rag_documents_document_group_id_fkey"),
        "rag_documents",
        "rag_document_groups",
        ["document_group_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        op.f("rag_documents_grouped_has_edition_check"),
        "rag_documents",
        "document_group_id IS NULL OR (edition_label IS NOT NULL AND edition_position IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("rag_documents_edition_decided_by_check"),
        "rag_documents",
        "edition_decided_by IN ('person', 'pattern')",
    )
    op.create_index(
        op.f("rag_documents_document_group_id_idx"), "rag_documents", ["document_group_id"]
    )
    op.create_index(
        "rag_documents_grouped_idx",
        "rag_documents",
        ["knowledge_base_id", "document_group_id"],
        postgresql_where=sa.text("document_group_id IS NOT NULL"),
    )
    op.add_column(
        "knowledge_bases",
        sa.Column("editions_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column(
        "knowledge_bases", sa.Column("edition_patterns", postgresql.JSONB(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("knowledge_bases", "edition_patterns")
    op.drop_column("knowledge_bases", "editions_enabled")
    op.drop_index("rag_documents_grouped_idx", table_name="rag_documents")
    op.drop_index(op.f("rag_documents_document_group_id_idx"), table_name="rag_documents")
    op.drop_constraint(
        op.f("rag_documents_edition_decided_by_check"), "rag_documents", type_="check"
    )
    op.drop_constraint(
        op.f("rag_documents_grouped_has_edition_check"), "rag_documents", type_="check"
    )
    op.drop_constraint(
        op.f("rag_documents_document_group_id_fkey"), "rag_documents", type_="foreignkey"
    )
    op.drop_column("rag_documents", "edition_is_duplicate")
    op.drop_column("rag_documents", "edition_decided_by")
    op.drop_column("rag_documents", "edition_position")
    op.drop_column("rag_documents", "edition_label")
    op.drop_column("rag_documents", "document_group_id")
    op.drop_table("rag_document_groups")
