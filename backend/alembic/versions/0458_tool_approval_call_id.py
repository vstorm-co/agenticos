"""Name the transcript call each tool approval decided.

A plan's receipt matched calls to its steps by tool name and guessed which call
did what, and said every write ran under the plan's one approval whether it had
or not. Each approval row now names the model's id for the call it decided, so
the transcript can say, per call, whether a click, a standing consent or the
plan let it run. Rows written before this have none.

Revision ID: 0458_tool_approval_call_id
Revises: 0457_tables_review_guards
Create Date: 2026-12-12
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0458_tool_approval_call_id"
down_revision: str = "0457_tables_review_guards"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column("tool_approvals", sa.Column("tool_call_id", sa.String(100), nullable=True))
    op.create_index(
        "ix_tool_approvals_run_call",
        "tool_approvals",
        ["run_id", "tool_call_id"],
        postgresql_where=sa.text("tool_call_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_tool_approvals_run_call", table_name="tool_approvals")
    op.drop_column("tool_approvals", "tool_call_id")
