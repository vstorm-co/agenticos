"""Store each event routine's optional selection of payload fields."""

import sqlalchemy as sa

from alembic import op

revision = "0418_routine_payload_fields"
down_revision = "0417_member_setup"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_triggers",
        sa.Column(
            "event_payload_fields",
            sa.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
    )
    op.create_check_constraint(
        "ck_trigger_event_payload_fields",
        "agent_triggers",
        "cardinality(event_payload_fields) <= 20 "
        "AND (trigger_type = 'event' OR cardinality(event_payload_fields) = 0)",
    )


def downgrade() -> None:
    connection = op.get_bind()
    connection.execute(sa.text("LOCK TABLE agent_triggers IN ACCESS EXCLUSIVE MODE"))
    selected = connection.scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM agent_triggers WHERE cardinality(event_payload_fields) > 0)"
        )
    )
    if selected:
        raise RuntimeError(
            "Clear every routine's event payload field selection before downgrading. "
            "Earlier releases send the default event context."
        )
    op.drop_constraint("ck_trigger_event_payload_fields", "agent_triggers", type_="check")
    op.drop_column("agent_triggers", "event_payload_fields")
