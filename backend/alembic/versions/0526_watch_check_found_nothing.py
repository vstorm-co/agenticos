"""Say on a watch's check that it found nothing.

Such a check is work the platform did for nobody, so the run lists and the counts of
the dashboard leave it out. The run keeps the answer from the moment the check ends:
its findings cannot tell later, because a finding moves to the newer run that
updates it.

Checks from before this revision are not filled in. They stay in the lists.

Revision ID: 0526_watch_check_found_nothing
Revises: 0525_workflow_started_by_person
"""

import sqlalchemy as sa

from alembic import op

revision = "0526_watch_check_found_nothing"
down_revision = "0525_workflow_started_by_person"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_runs",
        sa.Column("found_nothing", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("agent_runs", "found_nothing")
