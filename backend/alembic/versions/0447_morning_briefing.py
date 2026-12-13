"""What the morning briefing reads beyond watch findings (#3959).

`organization_members.briefed_at` is when the person's last briefing looked,
so the next one covers what came after; existing members read as never
briefed. `agent_runs.held_back_calls` counts the gated calls an unattended run
refused and left in its answer for the person; existing runs count none.
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0447_morning_briefing"
down_revision: str = "0446_run_outcome_reports"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "organization_members",
        sa.Column("briefed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "agent_runs",
        sa.Column("held_back_calls", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("agent_runs", "held_back_calls")
    op.drop_column("organization_members", "briefed_at")
