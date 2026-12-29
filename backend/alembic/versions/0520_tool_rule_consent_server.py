"""Keep the server a standing consent was given for.

A connection keeps its id when somebody points it at another server, so the id alone
would let a consent follow it there. `server` is the address the connection had: the
host, and a hash of the path. A consent to a tool that is not behind a connection has none.

No data moves: `tool_rule_consents` has had nothing that writes it before this revision.

Revision ID: 0520_tool_rule_consent_server
Revises: 0519_tool_approval_by_rule
Create Date: 2026-12-29
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0520_tool_rule_consent_server"
down_revision: str = "0519_tool_approval_by_rule"
branch_labels: None = None
depends_on: None = None

_SERVER = "tool_rule_consents_ck_tool_rule_consent_server_check"


def upgrade() -> None:
    op.add_column(
        "tool_rule_consents",
        sa.Column("server", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_check_constraint(
        op.f(_SERVER), "tool_rule_consents", "(connection_id IS NULL) = (server IS NULL)"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(_SERVER), "tool_rule_consents", type_="check")
    op.drop_column("tool_rule_consents", "server")
