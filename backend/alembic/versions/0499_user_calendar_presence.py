"""Let a person switch off being shown as in a meeting from their calendar (#3902).

A person with a connected Google or Microsoft calendar is shown to colleagues as
*In a meeting* while their calendar says they are busy, and until when; never a
title or who else is invited. `users.calendar_presence` is their switch.

It starts off for everybody who had already connected a Google or Microsoft
account when this ran: they gave that consent for their agents, not for
colleagues, so they turn it on themselves under **Status**. Everybody else, and
everybody created later, starts with it on; the state only appears once a
calendar account with permission to read it is connected.

The downgrade drops the column, which loses only who has it on or off.

Revision ID: 0499_user_calendar_presence
Revises: 0498_user_statuses
Create Date: 2026-12-12
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0499_user_calendar_presence"
down_revision: str = "0498_user_statuses"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("calendar_presence", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    # The providers `calendar_presence.PRODUCT_FOR` reads, as they are today; an
    # account whose consent never completed was never readable, so it is left on.
    op.execute(
        """
        UPDATE users SET calendar_presence = false
        WHERE id IN (
            SELECT user_id FROM mcp_connections
            WHERE scope = 'user' AND purpose = 'account' AND user_id IS NOT NULL
              AND catalog_key IN ('google', 'microsoft')
              AND (oauth_payload IS NOT NULL OR auth_token IS NOT NULL)
        )
        """
    )


def downgrade() -> None:
    op.drop_column("users", "calendar_presence")
