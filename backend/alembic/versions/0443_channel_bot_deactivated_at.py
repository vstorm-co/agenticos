"""Record when a channel bot was switched off.

Housekeeping suggests deleting a bot that has been off a long time, which needs
the time it went off. Bots already off carry the upgrade's date: nothing says
when they were switched off, and the later date offers none of them for deletion
early.

Revision ID: 0443_channel_bot_deactivated_at
Revises: 0442_watch_run_last_uses
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0443_channel_bot_deactivated_at"
down_revision: str | None = "0442_watch_run_last_uses"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "channel_bots", sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute("UPDATE channel_bots SET deactivated_at = now() WHERE is_active = false")


def downgrade() -> None:
    op.drop_column("channel_bots", "deactivated_at")
