"""Comments on a table record, for the record's page (#3900).

`record_comments` holds comments and one level of replies on a record, readable
by anybody who can view its table. Each keeps the member it was written as, the
source that wrote it and the people it named. Comments go with their record,
their table and their organization.

The downgrade drops the table, which loses every comment.

Revision ID: 0433_record_comments
Revises: 0432_record_history_source
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0433_record_comments"
down_revision: str = "0432_record_history_source"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.create_table(
        "record_comments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("table_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("record_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("author_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "mentions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "char_length(body) BETWEEN 1 AND 10000",
            name=op.f("record_comments_body_length_check"),
        ),
        sa.ForeignKeyConstraint(
            ["author_user_id"],
            ["users.id"],
            name=op.f("record_comments_author_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            name="record_comments_org_table_fkey",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("record_comments_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["record_comments.id"],
            name=op.f("record_comments_parent_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["record_id"],
            ["virtual_table_records.id"],
            name=op.f("record_comments_record_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("record_comments_pkey")),
    )
    op.create_index(
        "record_comments_record_created_idx",
        "record_comments",
        ["record_id", "created_at"],
        unique=False,
    )
    op.create_index("record_comments_parent_idx", "record_comments", ["parent_id"], unique=False)


def downgrade() -> None:
    op.drop_index("record_comments_parent_idx", table_name="record_comments")
    op.drop_index("record_comments_record_created_idx", table_name="record_comments")
    op.drop_table("record_comments")
