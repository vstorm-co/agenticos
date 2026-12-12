"""Import a CSV file into a table in the background.

The console imported a file by reading it whole in the browser and sending its
rows two hundred at a time, so a file of gigabytes ran the tab out of memory and
closing the tab ended the import. `table_imports` is one such file instead: the
browser sends it in fixed-size parts and the worker reads it a batch of rows at
a time, keeping the byte it reached, the counts and the first refused rows here
so progress outlives the tab and a worker restart re-reads no row it wrote.

One unfinished import a table at a time, by a partial unique index.

Revision ID: 0456_table_imports
Revises: 0455_image_prompt_exhaustive
Create Date: 2026-12-12
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0456_table_imports"
down_revision: str = "0455_image_prompt_exhaustive"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.create_table(
        "table_imports",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("table_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("api_key_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("received_bytes", sa.BigInteger(), nullable=False),
        sa.Column("part_bytes", sa.Integer(), nullable=False),
        sa.Column("delimiter", sa.String(length=1), nullable=False),
        sa.Column("mapping", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("update_existing", sa.Boolean(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=True),
        sa.Column("time_zone", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("stop_reason", sa.String(length=16), nullable=True),
        sa.Column("offset", sa.BigInteger(), nullable=False),
        sa.Column("rows_read", sa.Integer(), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.Column("updated", sa.Integer(), nullable=False),
        sa.Column("refused", sa.Integer(), nullable=False),
        sa.Column("failures", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("stored", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('uploading', 'running', 'done', 'stopped')",
            name=op.f("table_imports_state_check"),
        ),
        sa.CheckConstraint(
            "stop_reason IS NULL OR stop_reason IN "
            "('asked', 'limit', 'access', 'unreadable', 'expired', 'failed')",
            name=op.f("table_imports_stop_reason_check"),
        ),
        sa.CheckConstraint(
            "delimiter IN (',', ';', '\t')", name=op.f("table_imports_delimiter_check")
        ),
        sa.CheckConstraint(
            "size_bytes > 0 AND part_bytes > 0 AND received_bytes BETWEEN 0 AND size_bytes "
            'AND "offset" BETWEEN 0 AND size_bytes',
            name=op.f("table_imports_bytes_check"),
        ),
        sa.CheckConstraint(
            "rows_read >= 0 AND created >= 0 AND updated >= 0 AND refused >= 0",
            name=op.f("table_imports_counts_check"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(mapping) = 'array' AND jsonb_typeof(failures) = 'array'",
            name=op.f("table_imports_arrays_check"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("table_imports_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("table_imports_created_by_fkey"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "table_id"],
            ["virtual_tables.organization_id", "virtual_tables.id"],
            name="table_imports_org_table_fkey",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("table_imports_pkey")),
    )
    op.create_index("table_imports_table_idx", "table_imports", ["table_id", "created_at"])
    op.create_index("table_imports_sweep_idx", "table_imports", ["state", "updated_at"])
    op.create_index(
        "uq_table_imports_unfinished",
        "table_imports",
        ["table_id"],
        unique=True,
        postgresql_where=sa.text("state IN ('uploading', 'running')"),
    )


def downgrade() -> None:
    op.drop_index("uq_table_imports_unfinished", table_name="table_imports")
    op.drop_index("table_imports_sweep_idx", table_name="table_imports")
    op.drop_index("table_imports_table_idx", table_name="table_imports")
    op.drop_table("table_imports")
