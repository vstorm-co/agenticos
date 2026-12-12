"""Let a person switch off being shown as in a meeting from their calendar (#3902).

A person with a connected Google or Microsoft calendar is shown to colleagues as
*In a meeting* while their calendar says they are busy, and until when; never a
title or who else is invited. `users.calendar_presence` is their switch. It is on
for everybody, including the people who exist now: the state only appears for
somebody who already connected a calendar account with permission to read it.

The downgrade drops the column, which loses only who switched it off.

Revision ID: 0433_user_calendar_presence
Revises: 0432_user_statuses
Create Date: 2026-12-12
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0433_user_calendar_presence"
down_revision: str = "0432_user_statuses"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("calendar_presence", sa.Boolean(), server_default=sa.true(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "calendar_presence")
