"""Say on a workflow step's run whether a person started the workflow.

A step's run names the member its workflow runs as, whoever or whatever started
it, so a workflow fired by a schedule read as that member using an agent. The
answer is on `workflow_runs`, three joins away and deleted by workflow history
retention; a dashboard aggregate looking it up per run took up to sixteen times
as long, so the run keeps it.

Only workflow runs are filled in: a step's run, then what it delegated. One whose
workflow history is already gone stays null, which never counts as somebody's use.

Revision ID: 0523_workflow_started_by_person
Revises: 0522_model_member_assertion
"""

import sqlalchemy as sa

from alembic import op

revision = "0523_workflow_started_by_person"
down_revision = "0522_model_member_assertion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_runs", sa.Column("workflow_started_by_person", sa.Boolean(), nullable=True)
    )
    op.execute(
        """
        UPDATE agent_runs
        SET workflow_started_by_person =
            workflow_runs.triggered_by IN ('api', 'websocket', 'chat')
            OR (workflow_runs.triggered_by = 'app' AND NOT workflow_runs.public_origin)
        FROM node_attempts
        JOIN node_runs ON node_runs.id = node_attempts.node_run_id
        JOIN workflow_runs ON workflow_runs.id = node_runs.workflow_run_id
        WHERE node_attempts.agent_run_id = agent_runs.id
          AND agent_runs.surface = 'workflow'
        """
    )
    op.execute(
        """
        UPDATE agent_runs AS delegated
        SET workflow_started_by_person = step.workflow_started_by_person
        FROM agent_runs AS step
        WHERE step.id = delegated.parent_run_id
          AND step.workflow_started_by_person IS NOT NULL
        """
    )


def downgrade() -> None:
    op.drop_column("agent_runs", "workflow_started_by_person")
