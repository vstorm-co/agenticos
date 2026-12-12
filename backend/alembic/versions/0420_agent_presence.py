"""Record a run's current step, and let a person pin agents (agent presence).

The chat sidebar shows each of a person's agents with what it is doing for them
now: working, waiting on them, stopped, or done with a result they have not
opened. Two things it needs were not stored anywhere:

- **The step.** A run beats `heartbeat_at` every few seconds from the process
  executing it; `current_step` and `current_step_at` ride on the same beat, so
  "Searching knowledge · 2 min" costs no extra writes beyond one per change of
  tool. Both are nullable and stay null on every run that predates them.
- **Pins.** `agent_pins` is one row per (person, agent), shaped like
  `conversation_favourites` for the same reason: an agent is shared by its
  organization, and a pin is one reader's.

The downgrade drops both, which loses only pins and transient step labels.

Revision ID: 0420_agent_presence
Revises: 0419_routine_payload_fields
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0420_agent_presence"
down_revision: str = "0419_routine_payload_fields"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("current_step", sa.String(length=128), nullable=True))
    op.add_column(
        "agent_runs", sa.Column("current_step_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_table(
        "agent_pins",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"], name="agent_pins_agent_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="agent_pins_user_id_fkey", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", "agent_id", name="agent_pins_pkey"),
    )
    op.create_index("agent_pins_agent_id_idx", "agent_pins", ["agent_id"], unique=False)


def downgrade() -> None:
    op.drop_index("agent_pins_agent_id_idx", table_name="agent_pins")
    op.drop_table("agent_pins")
    op.drop_column("agent_runs", "current_step_at")
    op.drop_column("agent_runs", "current_step")
