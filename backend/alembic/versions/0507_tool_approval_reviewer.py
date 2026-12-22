"""Record an in-run approval reviewer as the decider of the tool calls it approved."""

import sqlalchemy as sa

from alembic import op

revision = "0507_tool_approval_reviewer"
down_revision = "0506_workspace_file_digests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tool_approvals", sa.Column("decided_by_reviewer", sa.String(40), nullable=True))
    op.drop_constraint("ck_tool_approval_decided_via", "tool_approvals", type_="check")
    op.create_check_constraint(
        "ck_tool_approval_decided_via",
        "tool_approvals",
        "decided_via IN ('click', 'standing', 'plan', 'reviewer')",
    )
    op.create_check_constraint(
        "ck_tool_approval_reviewer",
        "tool_approvals",
        "(decided_via = 'reviewer') = (decided_by_reviewer IS NOT NULL)",
    )


def downgrade() -> None:
    # A reviewer's rows have no person to fall back on: they read as a click, the
    # value every row had before, and lose the reviewer's name with the column.
    op.drop_constraint("ck_tool_approval_reviewer", "tool_approvals", type_="check")
    op.drop_constraint("ck_tool_approval_decided_via", "tool_approvals", type_="check")
    op.execute("UPDATE tool_approvals SET decided_via = 'click' WHERE decided_via = 'reviewer'")
    op.create_check_constraint(
        "ck_tool_approval_decided_via",
        "tool_approvals",
        "decided_via IN ('click', 'standing', 'plan')",
    )
    op.drop_column("tool_approvals", "decided_by_reviewer")
