"""Record when calls began to be recorded against a person's own MCP connection.

A tool call names its connection from this revision on for a member's own
connection too, not only for the organization's. Nothing before says whether a
personal connection was used, so its "unused since" never reaches further back
than this instant. Written once and never moved, so running it again keeps the
first value.

Revision ID: 0432_personal_mcp_tracking
Revises: 0431_eval_suite_changes
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0432_personal_mcp_tracking"
down_revision: str | None = "0431_eval_suite_changes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "INSERT INTO usage_aggregations (name, aggregated_through) "
        "VALUES ('personal_mcp_calls_tracking_started', now()) ON CONFLICT (name) DO NOTHING"
    )


def downgrade() -> None:
    op.execute("DELETE FROM usage_aggregations WHERE name = 'personal_mcp_calls_tracking_started'")
