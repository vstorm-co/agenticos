"""Let a fill stop as failed when its job ends for good (#3959 review).

Revision ID: 0460_fill_stop_failed
Revises: 0459_workflow_run_notify
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0460_fill_stop_failed"
down_revision: str = "0459_workflow_run_notify"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "table_column_fills_stop_reason_check"
_BEFORE = "'asked', 'budget', 'limit', 'access', 'changed'"


def upgrade() -> None:
    op.drop_constraint(op.f(_NAME), "table_column_fills", type_="check")
    op.create_check_constraint(
        op.f(_NAME),
        "table_column_fills",
        f"stop_reason IS NULL OR stop_reason IN ({_BEFORE}, 'failed')",
    )


def downgrade() -> None:
    op.execute("UPDATE table_column_fills SET stop_reason = 'changed' WHERE stop_reason = 'failed'")
    op.drop_constraint(op.f(_NAME), "table_column_fills", type_="check")
    op.create_check_constraint(
        op.f(_NAME), "table_column_fills", f"stop_reason IS NULL OR stop_reason IN ({_BEFORE})"
    )
