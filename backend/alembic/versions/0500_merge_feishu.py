"""Join released Apps databases and existing Feishu preview databases.

The two branches change independent tables. Keep the preview revision intact
so upgrading a registered bot neither skips Apps nor recreates its receipts.
"""

revision: str = "0500_merge_feishu"
down_revision: tuple[str, str] = ("0499_artifact_files", "0498_feishu_channel")
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
