"""Record on a step's attempt what stood in for it, `reused` or `pinned`.

A retry hands on the original run's output for a step that had finished, and a
test run hands on a pinned step's output, without calling the step. The run view
shows those steps as such from the first read, so the dispatcher writes the kind
with the attempt it opens. The column is nullable and not backfilled: an attempt
made before this reads as one that ran.

A test run that continues from a step hands on the steps before it from an earlier
run, so the run also records which steps those were (`workflow_runs.reused_node_ids`),
and the dispatcher reads them as `reused` rather than `pinned`. Null for every run
that did not continue.

Revision ID: 0429_node_attempt_stand_in
Revises: 0428_workflow_input_notices
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0429_node_attempt_stand_in"
down_revision: str = "0428_workflow_input_notices"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column("node_attempts", sa.Column("stand_in", sa.String(length=16), nullable=True))
    op.add_column(
        "workflow_runs",
        sa.Column("reused_node_ids", postgresql.JSONB(none_as_null=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("workflow_runs", "reused_node_ids")
    op.drop_column("node_attempts", "stand_in")
