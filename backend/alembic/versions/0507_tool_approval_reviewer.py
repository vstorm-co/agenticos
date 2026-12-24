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
    # The older code knows no reviewer, and writing these rows down as somebody's
    # click would say a person approved what no person saw.
    if op.get_bind().scalar(
        sa.text("SELECT EXISTS (SELECT 1 FROM tool_approvals WHERE decided_via = 'reviewer')")
    ):
        raise RuntimeError(
            "An approval reviewer has decided tool calls, and the version before "
            "0507_tool_approval_reviewer can only record people's decisions. Restore a "
            "backup taken before the upgrade instead of downgrading."
        )
    # The older code refuses a spec with a field it does not know.
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM agents WHERE"
            " jsonb_typeof(draft_spec -> 'approval_reviewer') = 'object')"
            " OR EXISTS (SELECT 1 FROM agent_versions WHERE"
            " jsonb_typeof(spec -> 'approval_reviewer') = 'object')"
        )
    ):
        raise RuntimeError(
            "Saved agents name an approval reviewer, and the version before "
            "0507_tool_approval_reviewer cannot read them. Restore a backup taken before "
            "the upgrade instead of downgrading."
        )
    op.execute(
        "UPDATE agents SET draft_spec = draft_spec - 'approval_reviewer'"
        " WHERE draft_spec -> 'approval_reviewer' IS NOT NULL"
    )
    op.execute(
        "UPDATE agent_versions SET spec = spec - 'approval_reviewer'"
        " WHERE spec -> 'approval_reviewer' IS NOT NULL"
    )
    op.drop_constraint("ck_tool_approval_reviewer", "tool_approvals", type_="check")
    op.drop_constraint("ck_tool_approval_decided_via", "tool_approvals", type_="check")
    op.create_check_constraint(
        "ck_tool_approval_decided_via",
        "tool_approvals",
        "decided_via IN ('click', 'standing', 'plan')",
    )
    op.drop_column("tool_approvals", "decided_by_reviewer")
