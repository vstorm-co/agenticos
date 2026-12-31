"""A person may answer an approval of a call through their own MCP account.

Revision ID: 0524_own_account_approvals
Revises: 0523_workflow_agent_stop
Create Date: 2026-12-31

Expand only. Calls already waiting keep their approvers: `person_may_answer` is
false for every existing row, because whose account they act through was not recorded.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0524_own_account_approvals"
down_revision: str | None = "0523_workflow_agent_stop"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tool_approvals",
        sa.Column("person_may_answer", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "organizations",
        sa.Column(
            "members_approve_own_accounts",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    op.drop_column("organizations", "members_approve_own_accounts")
    op.drop_column("tool_approvals", "person_may_answer")
