"""Record a tool call that ran under an approved plan (#3904).

A person approves an operator's plan once, and each listed call it covers runs
without a click of its own. Such a call's approval row says so: `decided_via` is
`plan` and `plan_approval_id` names the plan's own approval, so the audit trail
shows which click authorised it. Rows written before stay as they are.

Downgrade refuses while a plan-approved row exists, rather than rewriting how a
recorded decision was made.

Revision ID: 0430_tool_approval_plan
Revises: 0429_calendar_timeline_views
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0430_tool_approval_plan"
down_revision: str = "0429_calendar_timeline_views"
branch_labels: None = None
depends_on: None = None

_VIA = "tool_approvals_ck_tool_approval_decided_via_check"
_PLAN = "tool_approvals_ck_tool_approval_plan_check"


def upgrade() -> None:
    op.add_column(
        "tool_approvals",
        sa.Column("plan_approval_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        op.f("tool_approvals_plan_approval_id_fkey"),
        "tool_approvals",
        "tool_approvals",
        ["plan_approval_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_tool_approvals_plan_approval_id",
        "tool_approvals",
        ["plan_approval_id"],
        postgresql_where=sa.text("plan_approval_id IS NOT NULL"),
    )
    op.drop_constraint(op.f(_VIA), "tool_approvals", type_="check")
    op.create_check_constraint(
        op.f(_VIA), "tool_approvals", "decided_via IN ('click', 'standing', 'plan')"
    )
    op.create_check_constraint(
        op.f(_PLAN), "tool_approvals", "(decided_via = 'plan') = (plan_approval_id IS NOT NULL)"
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM tool_approvals WHERE decided_via = 'plan') THEN
                RAISE EXCEPTION 'Plan-approved tool calls exist; their record cannot be downgraded';
            END IF;
        END $$;
        """
    )
    op.drop_constraint(op.f(_PLAN), "tool_approvals", type_="check")
    op.drop_constraint(op.f(_VIA), "tool_approvals", type_="check")
    op.create_check_constraint(op.f(_VIA), "tool_approvals", "decided_via IN ('click', 'standing')")
    op.drop_index("ix_tool_approvals_plan_approval_id", table_name="tool_approvals")
    op.drop_constraint(
        op.f("tool_approvals_plan_approval_id_fkey"), "tool_approvals", type_="foreignkey"
    )
    op.drop_column("tool_approvals", "plan_approval_id")
