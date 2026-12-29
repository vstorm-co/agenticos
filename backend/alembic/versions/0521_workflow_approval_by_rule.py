"""Say on a workflow step's request when an organization's rule asked for it.

`required_by_org` marks a call that a tool rule of the organization asks about.
`standing` marks one that ran under a consent somebody gave to that rule in advance for
the workflow's version: an approved row with the person who consented, which nobody was
asked to decide.

No data moves: both are false on every row there is.

Revision ID: 0521_workflow_approval_by_rule
Revises: 0520_tool_rule_consent_server
Create Date: 2026-12-29
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0521_workflow_approval_by_rule"
down_revision: str = "0520_tool_rule_consent_server"
branch_labels: None = None
depends_on: None = None

_STANDING = "workflow_approvals_ck_workflow_approval_standing_check"


def upgrade() -> None:
    for name in ("required_by_org", "standing"):
        op.add_column(
            "workflow_approvals",
            sa.Column(name, sa.Boolean(), server_default=sa.text("false"), nullable=False),
        )
    op.create_check_constraint(
        op.f(_STANDING),
        "workflow_approvals",
        "NOT standing OR (required_by_org AND status = 'approved')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f(_STANDING), "workflow_approvals", type_="check")
    op.drop_column("workflow_approvals", "standing")
    op.drop_column("workflow_approvals", "required_by_org")
