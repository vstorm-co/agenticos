"""Keep page approvals separate from replaying the source agent run.

A page can ask for an approved action after its source run has completed. The
existing queue owns the decision, while the source call, requester and one-use
claim bind execution to that exact action. Claims commit before external work;
an interrupted call is never automatically sent again. Existing approvals keep
null page fields and their ordinary run-resume behavior.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0392_mcp_app_approvals"
down_revision: str | None = "0391_mcp_apps"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("tool_approvals", "tool_id", type_=sa.String(128), existing_type=sa.String(64))
    op.add_column(
        "tool_approvals",
        sa.Column("mcp_app_tool_call_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "tool_approvals",
        sa.Column("mcp_app_requester_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "tool_approvals",
        sa.Column("mcp_app_consumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_foreign_key(
        "tool_approvals_mcp_app_tool_call_id_fkey",
        "tool_approvals",
        "tool_calls",
        ["mcp_app_tool_call_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "tool_approvals_mcp_app_requester_id_fkey",
        "tool_approvals",
        "users",
        ["mcp_app_requester_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(
            sa.text("SELECT count(*) FROM tool_approvals WHERE mcp_app_tool_call_id IS NOT NULL")
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Page action history cannot be read safely by older code; restore a pre-MCP-Apps backup to downgrade"
        )
    # Refuse truncating a server's valid 128-character MCP tool name.
    if (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM tool_approvals WHERE length(tool_id) > 64"))
        .scalar_one()
    ):
        raise RuntimeError(
            "Remove approvals with tool names longer than 64 characters before downgrading"
        )
    op.drop_constraint(
        "tool_approvals_mcp_app_requester_id_fkey", "tool_approvals", type_="foreignkey"
    )
    op.drop_constraint(
        "tool_approvals_mcp_app_tool_call_id_fkey", "tool_approvals", type_="foreignkey"
    )
    op.drop_column("tool_approvals", "mcp_app_consumed_at")
    op.drop_column("tool_approvals", "mcp_app_requester_id")
    op.drop_column("tool_approvals", "mcp_app_tool_call_id")
    op.alter_column("tool_approvals", "tool_id", type_=sa.String(64), existing_type=sa.String(128))
