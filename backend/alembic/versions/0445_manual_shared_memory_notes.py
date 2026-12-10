"""Track personal notes created by users and allow direct organization notes.

Published copies keep their source link and its deletion cascade. A null
source identifies a note with no personal original.
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0445_manual_shared_memory_notes"
down_revision: str = "0444_memory_claim_supersedes_idx"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.alter_column("shared_memory_notes", "source_id", existing_type=sa.UUID(), nullable=True)
    op.create_index(
        "uq_shared_memory_note_manual_name",
        "shared_memory_notes",
        ["organization_id", "scope_key", "name"],
        unique=True,
        postgresql_where=sa.text("source_id IS NULL"),
    )
    op.add_column(
        "agent_memory_files",
        sa.Column("manually_created", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    # PostgreSQL refuses this downgrade while notes with no personal original exist.
    op.alter_column("shared_memory_notes", "source_id", existing_type=sa.UUID(), nullable=False)
    op.drop_index("uq_shared_memory_note_manual_name", table_name="shared_memory_notes")
    op.drop_column("agent_memory_files", "manually_created")
