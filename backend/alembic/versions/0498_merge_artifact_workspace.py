"""Join existing Apps preview databases and the released authorization migrations."""

revision: str = "0498_merge_artifact_workspace"
down_revision: tuple[str, str] = ("0497_interactions_model_api", "0492_artifact_workspace")
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
