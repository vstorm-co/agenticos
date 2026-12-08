"""Let an organization cap how many agents take part in one console chat.

A person may bring other agents into a console chat with `@`, and an agent may
pass the turn to one of them. `max_agents_per_chat` is how many may take part in
one chat, counting the one it started with; existing organizations get the
default of 6. Reserve participants in the conversation row before they answer
so concurrent prompts cannot both claim its final slot. Existing assistant
messages are counted when a console conversation next admits an agent.

Revision ID: 0421_max_agents_per_chat
Revises: 0420_agent_presence
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0421_max_agents_per_chat"
down_revision: str = "0420_agent_presence"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("max_agents_per_chat", sa.SmallInteger(), server_default="6", nullable=False),
    )

    op.add_column(
        "conversations",
        sa.Column(
            "admitted_agent_ids",
            postgresql.ARRAY(postgresql.UUID(as_uuid=True)),
            nullable=False,
            server_default=sa.text("'{}'::uuid[]"),
        ),
    )


def downgrade() -> None:
    op.drop_column("conversations", "admitted_agent_ids")
    op.drop_column("organizations", "max_agents_per_chat")
