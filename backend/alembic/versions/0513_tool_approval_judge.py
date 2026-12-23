"""Record a tool-call judge as the decider of the tool calls it refused.

A judge's refusal is a `rejected` approval row with `decided_via = 'judge'` and
`decided_by_judge` naming it. Its name is kept rather than a reference, because
the agent's spec may drop or rename the judge and the row has to keep saying who
decided.

The `decided_via` check is rebuilt from the values the database already allows
plus `judge`, not from a fixed list, so this composes with any other revision that
adds a value of its own, in either order. Downgrade refuses while a judge's row
exists, rather than rewriting how a recorded decision was made.

Revision ID: 0513_tool_approval_judge
Revises: 0512_chat_source_rooms
Create Date: 2026-12-24
"""

import re

import sqlalchemy as sa

from alembic import op

revision: str = "0513_tool_approval_judge"
down_revision: str = "0512_chat_source_rooms"
branch_labels: None = None
depends_on: None = None

_VIA = "tool_approvals_ck_tool_approval_decided_via_check"
_JUDGE = "tool_approvals_ck_tool_approval_judge_check"
_REJECTS = "tool_approvals_ck_tool_approval_judge_rejects_check"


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
    op.add_column("tool_approvals", sa.Column("decided_by_judge", sa.String(40), nullable=True))
    allowed = _allowed_via()
    if "judge" not in allowed:
        _replace_via([*allowed, "judge"])
    op.create_check_constraint(
        op.f(_JUDGE), "tool_approvals", "(decided_via = 'judge') = (decided_by_judge IS NOT NULL)"
    )
    op.create_check_constraint(
        op.f(_REJECTS), "tool_approvals", "decided_via <> 'judge' OR status = 'rejected'"
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM tool_approvals WHERE decided_via = 'judge') THEN
                RAISE EXCEPTION 'Tool calls refused by a judge exist; their record cannot be downgraded';
            END IF;
        END $$;
        """
    )
    op.drop_constraint(op.f(_REJECTS), "tool_approvals", type_="check")
    op.drop_constraint(op.f(_JUDGE), "tool_approvals", type_="check")
    _replace_via([value for value in _allowed_via() if value != "judge"])
    op.drop_column("tool_approvals", "decided_by_judge")
