"""A new organization starts with its briefing and watches on (#3959).

`proactive_enabled` and `proactive_watches_enabled` now default to on. The
morning briefing is counts and spends nothing; suggestions from conversations
still wait for a model somebody chooses, and until then the briefing tells
whoever may choose one. Existing organizations keep the values they hold: an
Off nobody changed cannot be told apart from an Off somebody chose.
"""

from alembic import op

revision: str = "0453_proactivity_on_by_default"
down_revision: str = "0452_routines_trust_agent_on"
branch_labels: None = None
depends_on: None = None

COLUMNS = ("proactive_enabled", "proactive_watches_enabled")


def upgrade() -> None:
    for column in COLUMNS:
        op.alter_column("organizations", column, server_default="true")


def downgrade() -> None:
    for column in COLUMNS:
        op.alter_column("organizations", column, server_default="false")
