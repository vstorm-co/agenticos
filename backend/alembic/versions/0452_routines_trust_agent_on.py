"""A new organization lets its routines trust their agent (#3959).

`routines_may_trust_agent` now defaults to on, so a schedule routine whose
agent gains a tool keeps running instead of stopping for a new review.
Choosing it per routine still takes `approvals:decide`. Existing organizations
keep the value they hold: an Off nobody changed cannot be told apart from an
Off somebody chose.
"""

from alembic import op

revision: str = "0452_routines_trust_agent_on"
down_revision: str = "0451_record_history_retype"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.alter_column("organizations", "routines_may_trust_agent", server_default="true")


def downgrade() -> None:
    op.alter_column("organizations", "routines_may_trust_agent", server_default="false")
