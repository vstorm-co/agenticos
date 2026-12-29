"""Keep thread roots when a member hides or withdraws a room message.

Revision ID: 0503_room_message_removal
Revises: 0502_rooms
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0503_room_message_removal"
down_revision: str | None = "0502_rooms"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column("room_removed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "room_message_hides",
        sa.Column(
            "message_id",
            sa.Uuid(),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
    )
    op.create_index("room_message_hides_user_id_idx", "room_message_hides", ["user_id"])


def downgrade() -> None:
    op.drop_table("room_message_hides")
    op.drop_column("messages", "room_removed")
