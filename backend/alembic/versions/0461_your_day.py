"""Store the current private briefing and per-membership choices (#4028).

Revision ID: 0461_your_day
Revises: 0460_fill_stop_failed
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0461_your_day"
down_revision: str = "0460_fill_stop_failed"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("briefing_day", sa.Date(), nullable=True))
    for name in ("your_day", "briefing_preferences"):
        op.add_column("organization_members", sa.Column(name, postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_runs", "briefing_day")
    for name in ("briefing_preferences", "your_day"):
        op.drop_column("organization_members", name)
