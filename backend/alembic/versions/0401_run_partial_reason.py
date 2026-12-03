"""Record why a completed run's answer is partial.

`agent_runs.partial_reason` is null for a whole answer and one of four values
for a `completed` run that wrapped up at a limit, missed its goal or skipped a
required check. `messages.partial_reason` keeps the same value on the answer
row, because run retention deletes runs and a chat reads its badge from the
message. Existing rows stay null: none of them recorded a reason.

Downgrade drops the checks and the columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0401_run_partial_reason"
down_revision: str | None = "0400_sync_manual_schedule"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("partial_reason", sa.String(), nullable=True))
    op.create_check_constraint(
        op.f("agent_runs_ck_agent_runs_partial_reason_check"),
        "agent_runs",
        "partial_reason IS NULL OR partial_reason IN "
        "('request_limit', 'tool_calls_limit', 'goal_unmet', 'unverified')",
    )
    op.add_column("messages", sa.Column("partial_reason", sa.String(), nullable=True))
    op.create_check_constraint(
        op.f("messages_ck_messages_partial_reason_check"),
        "messages",
        "partial_reason IS NULL OR partial_reason IN "
        "('request_limit', 'tool_calls_limit', 'goal_unmet', 'unverified')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("messages_ck_messages_partial_reason_check"), "messages", type_="check")
    op.drop_column("messages", "partial_reason")
    op.drop_constraint(
        op.f("agent_runs_ck_agent_runs_partial_reason_check"), "agent_runs", type_="check"
    )
    op.drop_column("agent_runs", "partial_reason")
