"""Emoji reactions on chat messages (#3959).

One row per person, message and emoji. Reactions are social: ratings keep
their own table and meaning, so nothing is copied across.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0454_message_reactions"
down_revision: str = "0453_proactivity_on_by_default"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.create_table(
        "message_reactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("emoji", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.UniqueConstraint("message_id", "user_id", "emoji", name="uq_message_reaction"),
    )
    op.create_index("message_reactions_message_id_idx", "message_reactions", ["message_id"])
    op.create_index("message_reactions_user_id_idx", "message_reactions", ["user_id"])


def downgrade() -> None:
    op.drop_index("message_reactions_user_id_idx", table_name="message_reactions")
    op.drop_index("message_reactions_message_id_idx", table_name="message_reactions")
    op.drop_table("message_reactions")
