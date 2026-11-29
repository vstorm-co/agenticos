"""Freeze each eval side's answer price without guessing prices for older runs.

Existing arms remain NULL: their aggregate estimate cannot recover exact prices
for unequal models or a reused baseline. Quoted legacy runs refuse further paid
admission and request a fresh estimate; unquoted runs keep their old behavior.
The existing grading_estimate_usd already freezes one grading and is retained.
The append-only judge ledger records paid calls before scoring can fail.
Judge UUIDs survive run retention so missing costs remain visibly partial;
only deleting the owning attempt removes the receipt.
Stop old API and workers before upgrade; older writers do not record side prices.
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0389_eval_arm_answer_prices"
down_revision: str = "0388_desktop_install_snooze"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column("eval_run_arms", sa.Column("answer_usd", sa.Numeric(38, 6), nullable=True))
    op.create_table(
        "eval_run_case_judge_runs",
        sa.Column(
            "agent_run_id",
            sa.UUID(),
            primary_key=True,
        ),
        sa.Column(
            "eval_run_case_id",
            sa.UUID(),
            sa.ForeignKey("eval_run_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "organization_id",
            sa.UUID(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index(
        "eval_run_case_judge_runs_eval_run_case_id_idx",
        "eval_run_case_judge_runs",
        ["eval_run_case_id"],
    )
    op.create_index(
        "eval_run_case_judge_runs_organization_id_idx",
        "eval_run_case_judge_runs",
        ["organization_id"],
    )


def downgrade() -> None:
    op.drop_table("eval_run_case_judge_runs")
    op.drop_column("eval_run_arms", "answer_usd")
