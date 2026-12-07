"""Join the native integration history with the released sync schedule migration.

Keep both parent revisions intact so databases on either branch can advance
without reapplying a revision already recorded in their history.
"""

revision: str = "0401_merge_sync_schedule"
down_revision: tuple[str, ...] = ("0400_merge_integration_histories", "0400_sync_manual_schedule")
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
