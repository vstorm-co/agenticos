"""Record when what an eval suite checks last changed, and whether a scheduled run followed a change.

Housekeeping suggests running a scheduled suite on change only when most of its
scheduled runs checked nothing new. Suites carry the upgrade's date as their
last change: nothing says what changed before, and counting the first run after
the upgrade as following a change suggests nothing early. Results already
recorded are left unknown and never counted.

Revision ID: 0431_eval_suite_changes
Revises: 0430_api_key_revocation_warning
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0431_eval_suite_changes"
down_revision: str | None = "0430_api_key_revocation_warning"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("eval_suites", sa.Column("changed_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE eval_suites SET changed_at = now()")
    op.add_column("eval_suite_results", sa.Column("after_change", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("eval_suite_results", "after_change")
    op.drop_column("eval_suites", "changed_at")
