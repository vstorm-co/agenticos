"""Opt event routines into inline field references without reinterpreting stored prompts."""

import sqlalchemy as sa

from alembic import op

revision = "0419_routine_payload_fields"
down_revision = "0418_retention_fk_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_triggers",
        sa.Column(
            "event_prompt_template",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.create_check_constraint(
        "ck_trigger_event_prompt_template",
        "agent_triggers",
        "NOT event_prompt_template OR trigger_type = 'event'",
    )


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(sa.text("LOCK TABLE agent_triggers IN ACCESS EXCLUSIVE MODE"))
    selected = connection.scalar(
        sa.text("SELECT EXISTS (SELECT 1 FROM agent_triggers WHERE event_prompt_template)")
    )
    if selected:
        raise RuntimeError(
            "Disable every routine's event prompt template before downgrading. "
            "Earlier releases send the default event context."
        )
    op.drop_constraint("ck_trigger_event_prompt_template", "agent_triggers", type_="check")
    op.drop_column("agent_triggers", "event_prompt_template")
