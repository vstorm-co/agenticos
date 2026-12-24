"""A chat keeps the rooms its text comes from, past the runs that brought it in."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, UUID

from alembic import op

revision = "0512_chat_source_rooms"
down_revision = "0511_room_reads_and_polls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "conversations", sa.Column("source_room_ids", ARRAY(UUID(as_uuid=True)), nullable=True)
    )
    op.execute(
        "UPDATE conversations SET source_room_ids = quoted.rooms FROM ("
        " SELECT agent_runs.conversation_id, array_agg(DISTINCT room) AS rooms"
        " FROM agent_runs, unnest(agent_runs.source_room_ids) AS room"
        " WHERE agent_runs.conversation_id IS NOT NULL GROUP BY agent_runs.conversation_id"
        ") AS quoted WHERE conversations.id = quoted.conversation_id"
    )


def downgrade() -> None:
    op.drop_column("conversations", "source_room_ids")
