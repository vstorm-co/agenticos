"""How far a member has read a room, by message; and who a poll of an agent's is for."""

import sqlalchemy as sa

from alembic import op

revision = "0511_room_reads_and_polls"
down_revision = "0510_call_notes_author"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversation_reads", sa.Column("read_ordinal", sa.BigInteger(), nullable=True))
    op.execute(
        "UPDATE conversation_reads SET read_ordinal = (SELECT max(ordinal) FROM messages"
        " WHERE messages.conversation_id = conversation_reads.conversation_id"
        " AND messages.created_at <= conversation_reads.read_at) FROM conversations"
        " WHERE conversations.id = conversation_reads.conversation_id"
        " AND conversations.kind = 'room'"
    )
    op.add_column("room_polls", sa.Column("asked_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "room_polls_asked_by_fkey", "room_polls", "users", ["asked_by"], ["id"], ondelete="SET NULL"
    )
    op.create_index("room_polls_asked_by_idx", "room_polls", ["asked_by"])


def downgrade() -> None:
    op.drop_column("room_polls", "asked_by")
    op.drop_column("conversation_reads", "read_ordinal")
