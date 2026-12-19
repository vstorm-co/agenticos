"""Let a skill's Improve attempt search many variants of the skill's body.

`skill_improvement_runs.mode` says how a session's attempts reach their
candidate, as an agent session's does: `steps`, one proposal per attempt, or
`search`, many variants of the body scored on one agent's training questions
before the best goes through Changes and the usual skill check. Only an
improvement may search; a merge session stays `steps`. A search attempt is on
the stage `searching`, keeps its settings, the agent it answers with and its
progress in `skill_improvement_iterations.search`, and what it spent in
`search_cost_usd` - a skill session counts its spend on its own rows, never on
the runs it caused.

The variants share `improvement_search_variants` with an agent's search: a row
belongs to an agent attempt (`iteration_id`) or a skill attempt
(`skill_iteration_id`), never both, and to that attempt's organization through a
composite key, for which `skill_improvement_iterations` gains a unique
`(id, organization_id)`.

A skill check learns what such a search trained on: `skill_checks` gains
`evidence_run_ids` and `evidence_input_hashes`, so a copy of a training question
in any dataset the check asks - the skill's test set, another agent's questions -
is not measured, and `search_source`, the agent and dataset the checked text was
written from, which a reader must be able to run to read that text.

The downgrade deletes the skill attempts' variants - the column that names
their attempt goes - reads a `searching` skill session as `proposing`, adds each
attempt's search cost to its `cost_usd` so the session's spend keeps it, and drops
the mode, the search, its cost and the check's evidence and search source columns.

Revision ID: 0408_skill_improvement_search
Revises: 0400_sync_manual_schedule
Create Date: 2026-11-30
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0408_skill_improvement_search"
down_revision: str = "0400_sync_manual_schedule"
branch_labels: None = None
depends_on: None = None

_STAGES_BEFORE = "'analyzing', 'classifying', 'proposing', 'filtering', 'evaluating', 'judging'"
_STAGES = f"{_STAGES_BEFORE}, 'searching'"
_TABLE = "improvement_search_variants"


def _stages(stages: str) -> None:
    op.drop_constraint("ck_skill_improvement_run_stage", "skill_improvement_runs", type_="check")
    op.create_check_constraint(
        "ck_skill_improvement_run_stage",
        "skill_improvement_runs",
        f"stage IS NULL OR stage IN ({stages})",
    )


def upgrade() -> None:
    _stages(_STAGES)
    op.add_column(
        "skill_improvement_runs",
        sa.Column("mode", sa.String(length=16), server_default="steps", nullable=False),
    )
    op.create_check_constraint(
        "ck_skill_improvement_run_mode", "skill_improvement_runs", "mode IN ('steps', 'search')"
    )
    op.create_check_constraint(
        "ck_skill_improvement_run_search",
        "skill_improvement_runs",
        "mode = 'steps' OR purpose = 'improve'",
    )
    op.add_column(
        "skill_improvement_iterations",
        sa.Column("search", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "skill_improvement_iterations",
        sa.Column(
            "search_cost_usd",
            sa.Numeric(precision=38, scale=6),
            server_default="0",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_skill_search_cost",
        "skill_improvement_iterations",
        "search_cost_usd >= 0",
    )
    op.create_unique_constraint(
        "uq_skill_improvement_iterations_tenant",
        "skill_improvement_iterations",
        ["id", "organization_id"],
    )
    op.alter_column(_TABLE, "iteration_id", existing_type=sa.UUID(), nullable=True)
    op.add_column(_TABLE, sa.Column("skill_iteration_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("improvement_search_variants_skill_iteration_id_fkey"),
        _TABLE,
        "skill_improvement_iterations",
        ["skill_iteration_id", "organization_id"],
        ["id", "organization_id"],
        ondelete="CASCADE",
    )
    op.create_check_constraint(
        "ck_search_variant_owner", _TABLE, "(iteration_id IS NULL) <> (skill_iteration_id IS NULL)"
    )
    op.create_unique_constraint(
        "uq_improvement_search_variant_skill_text", _TABLE, ["skill_iteration_id", "text_hash"]
    )
    op.create_index(
        "ix_improvement_search_variants_skill_rank",
        _TABLE,
        ["skill_iteration_id", "status", "train_score"],
        unique=False,
    )
    op.add_column(
        "skill_checks",
        sa.Column(
            "evidence_run_ids", postgresql.ARRAY(sa.UUID()), server_default="{}", nullable=False
        ),
    )
    op.add_column(
        "skill_checks",
        sa.Column(
            "evidence_input_hashes",
            postgresql.ARRAY(sa.String(length=64)),
            server_default="{}",
            nullable=False,
        ),
    )
    op.add_column(
        "skill_checks",
        sa.Column("search_source", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("skill_checks", "search_source")
    op.drop_column("skill_checks", "evidence_input_hashes")
    op.drop_column("skill_checks", "evidence_run_ids")
    op.drop_index("ix_improvement_search_variants_skill_rank", table_name=_TABLE)
    op.drop_constraint("uq_improvement_search_variant_skill_text", _TABLE, type_="unique")
    op.drop_constraint("ck_search_variant_owner", _TABLE, type_="check")
    op.drop_constraint(
        op.f("improvement_search_variants_skill_iteration_id_fkey"), _TABLE, type_="foreignkey"
    )
    op.execute(f"DELETE FROM {_TABLE} WHERE skill_iteration_id IS NOT NULL")
    op.drop_column(_TABLE, "skill_iteration_id")
    op.alter_column(_TABLE, "iteration_id", existing_type=sa.UUID(), nullable=False)
    op.drop_constraint(
        "uq_skill_improvement_iterations_tenant", "skill_improvement_iterations", type_="unique"
    )
    op.execute(
        "UPDATE skill_improvement_iterations SET cost_usd = cost_usd + search_cost_usd "
        "WHERE search_cost_usd > 0"
    )
    op.drop_constraint("ck_skill_search_cost", "skill_improvement_iterations", type_="check")
    op.drop_column("skill_improvement_iterations", "search_cost_usd")
    op.drop_column("skill_improvement_iterations", "search")
    op.drop_constraint("ck_skill_improvement_run_search", "skill_improvement_runs", type_="check")
    op.drop_constraint("ck_skill_improvement_run_mode", "skill_improvement_runs", type_="check")
    op.drop_column("skill_improvement_runs", "mode")
    op.execute("UPDATE skill_improvement_runs SET stage = 'proposing' WHERE stage = 'searching'")
    _stages(_STAGES_BEFORE)
