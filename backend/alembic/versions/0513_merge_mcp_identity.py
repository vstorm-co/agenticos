"""Join the organization MCP identity merge and the released room migrations."""

revision: str = "0513_merge_mcp_identity"
down_revision: tuple[str, str] = ("0512_chat_source_rooms", "0500_merge_mcp_identity")
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
