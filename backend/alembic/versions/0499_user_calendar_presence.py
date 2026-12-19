"""Opt into sharing meeting presence from a connected calendar (#3902).

Connecting a calendar for an agent does not authorize sharing busy times with
colleagues. New and existing users must enable this separately under Status.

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
        sa.Column("calendar_presence", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "calendar_presence")
