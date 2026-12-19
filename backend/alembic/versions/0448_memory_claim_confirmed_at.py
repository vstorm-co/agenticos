"""When a source last repeated a claim's value (#3959).

`memory_claims.confirmed_at` is the latest effective time a source observation
repeated the claim, so a delivery from before it arriving late cannot replace a
value known to hold after it. Existing claims read as never repeated.
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0448_memory_claim_confirmed_at"
down_revision: str = "0447_morning_briefing"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "memory_claims",
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("memory_claims", "confirmed_at")
