"""Join the organization MCP identity migration and the released Apps file migrations."""

revision: str = "0500_merge_mcp_identity"
down_revision: tuple[str, str] = ("0499_artifact_files", "0498_mcp_identity")
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
