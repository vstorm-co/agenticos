"""A call's notes keep who wrote them, whose decision they become when it ends."""

import sqlalchemy as sa

from alembic import op

revision = "0510_call_notes_author"
down_revision = "0509_message_quote"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("room_calls", sa.Column("notes_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "room_calls_notes_by_fkey",
        "room_calls",
        "users",
        ["notes_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("room_calls_notes_by_idx", "room_calls", ["notes_by"])


def downgrade() -> None:
    op.drop_column("room_calls", "notes_by")
