"""Remember to tell a run's person when it ends.

An agent that starts a workflow either waits for it or stops waiting; a run that
outlived the wait ended with nobody told. A run now says whether the person it
acts for asked to hear when it ends. Every run written before this did not.

Revision ID: 0459_workflow_run_notify
Revises: 0458_tool_approval_call_id
Create Date: 2026-12-12
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0459_workflow_run_notify"
down_revision: str = "0458_tool_approval_call_id"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "workflow_runs",
        sa.Column("notify_when_done", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("workflow_runs", "notify_when_done")
