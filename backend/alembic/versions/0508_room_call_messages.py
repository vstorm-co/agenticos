"""A room's call is a message in it from its start, which its end fills in."""

import sqlalchemy as sa

from alembic import op

revision = "0508_room_call_messages"
down_revision = "0507_tool_approval_reviewer"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("room_calls", sa.Column("message_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "room_calls_message_id_fkey",
        "room_calls",
        "messages",
        ["message_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("room_calls_message_id_idx", "room_calls", ["message_id"])
    op.add_column("room_calls", sa.Column("minutes", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("room_calls", "minutes")
    op.drop_index("room_calls_message_id_idx", table_name="room_calls")
    op.drop_constraint("room_calls_message_id_fkey", "room_calls", type_="foreignkey")
    op.drop_column("room_calls", "message_id")
