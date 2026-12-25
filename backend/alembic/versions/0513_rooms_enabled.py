"""Let an organization suspend all rooms while retaining their history."""

import sqlalchemy as sa

from alembic import op

revision = "0513_rooms_enabled"
down_revision = "0512_chat_source_rooms"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("rooms_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_column("organizations", "rooms_enabled")
