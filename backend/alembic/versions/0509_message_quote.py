"""A reply inside a room's thread may quote one of the thread's own replies."""

import sqlalchemy as sa

from alembic import op

revision = "0509_message_quote"
down_revision = "0508_room_call_messages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("quoted_message_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "messages_quoted_message_id_fkey",
        "messages",
        "messages",
        ["quoted_message_id"],
        ["id"],
        ondelete="SET NULL",
    )
    # Nothing read this before: a phone now stays quiet about the organization's own room.
    op.execute(
        "UPDATE conversation_members SET muted = true FROM conversations"
        " WHERE conversations.id = conversation_members.conversation_id AND conversations.is_global"
    )
    # Partial: every message there is so far would be in it, quoting nothing.
    op.create_index(
        "messages_quoted_message_id_idx",
        "messages",
        ["quoted_message_id"],
        postgresql_where=sa.text("quoted_message_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("messages_quoted_message_id_idx", table_name="messages")
    op.drop_constraint("messages_quoted_message_id_fkey", "messages", type_="foreignkey")
    op.drop_column("messages", "quoted_message_id")
