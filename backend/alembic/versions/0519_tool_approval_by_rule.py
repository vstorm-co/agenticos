"""Say on a tool approval when an organization's rule asked for it, or refused the call.

`required_by_org` marks a call a tool rule of the organization asks about, so the
queue can say who asks and refuse to remember the answer. A call a rule refused is a
`rejected` row with `decided_via = 'rule'` and nobody named: rules may change or go,
and what they compare is not for everybody who reads the queue.

The `decided_via` check is rebuilt from the values the database already allows plus
`rule`, not from a fixed list, so this composes with any other revision that adds a
value of its own, in either order. Downgrade refuses while a rule's row exists,
rather than rewriting how a recorded decision was made.

Revision ID: 0519_tool_approval_by_rule
Revises: 0518_organization_tool_rules
Create Date: 2026-12-28
"""

import re

import sqlalchemy as sa

from alembic import op

revision: str = "0519_tool_approval_by_rule"
down_revision: str = "0518_organization_tool_rules"
branch_labels: None = None
depends_on: None = None

_VIA = "tool_approvals_ck_tool_approval_decided_via_check"
_REFUSES = "tool_approvals_ck_tool_approval_rule_refuses_check"


def _allowed_via() -> list[str]:
    """The `decided_via` values the check allows now, in the order it lists them."""
    definition = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = :name AND conrelid = 'tool_approvals'::regclass"
            ),
            {"name": _VIA},
        )
        .scalar_one()
    )
    return re.findall(r"'([a-z_]+)'", definition)


def _replace_via(values: list[str]) -> None:
    listed = ", ".join(f"'{value}'" for value in values)
    op.drop_constraint(op.f(_VIA), "tool_approvals", type_="check")
    op.create_check_constraint(op.f(_VIA), "tool_approvals", f"decided_via IN ({listed})")


def upgrade() -> None:
    op.add_column(
        "tool_approvals",
        sa.Column("required_by_org", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    allowed = _allowed_via()
    if "rule" not in allowed:
        _replace_via([*allowed, "rule"])
    op.create_check_constraint(
        op.f(_REFUSES), "tool_approvals", "decided_via <> 'rule' OR status = 'rejected'"
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM tool_approvals WHERE decided_via = 'rule') THEN
                RAISE EXCEPTION 'Tool calls refused by a rule exist; their record cannot be downgraded';
            END IF;
        END $$;
        """
    )
    op.drop_constraint(op.f(_REFUSES), "tool_approvals", type_="check")
    _replace_via([value for value in _allowed_via() if value != "rule"])
    op.drop_column("tool_approvals", "required_by_org")
