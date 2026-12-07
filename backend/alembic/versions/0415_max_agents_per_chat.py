"""Let an organization cap how many agents take part in one console chat.

A person may bring other agents into a console chat with `@`, and an agent may
pass the turn to one of them. `max_agents_per_chat` is how many may take part in
one chat, counting the one it started with; existing organizations get the
default of 6. The downgrade drops the column, which loses only that choice.

Revision ID: 0415_max_agents_per_chat
Revises: 0414_agent_presence
Create Date: 2026-12-07
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0415_max_agents_per_chat"
down_revision: str = "0414_agent_presence"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("max_agents_per_chat", sa.SmallInteger(), server_default="6", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("organizations", "max_agents_per_chat")
