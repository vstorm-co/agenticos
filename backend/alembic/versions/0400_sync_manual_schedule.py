"""Store a manual sync schedule as `NULL` and refuse any schedule below one minute.

`sync_sources.schedule_minutes` is `NULL` for a source that syncs only when asked.
The dispatcher treats every other value as a schedule, so a source stored with
`0` or a negative value synced on every tick. Those rows become `NULL`, which is
what `0` is documented to mean, and a check keeps the column at `NULL` or a
positive number.

Downgrade drops the check; the rows stay manual.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0400_sync_manual_schedule"
down_revision: str | None = "0399_account_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE sync_sources SET schedule_minutes = NULL WHERE schedule_minutes <= 0")
    op.create_check_constraint(
        op.f("sync_sources_schedule_minutes_positive_check"),
        "sync_sources",
        "schedule_minutes IS NULL OR schedule_minutes > 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("sync_sources_schedule_minutes_positive_check"), "sync_sources", type_="check"
    )
