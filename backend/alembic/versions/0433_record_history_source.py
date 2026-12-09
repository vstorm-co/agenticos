"""Record who or what made each change to a record, beside the member it ran as.

A record's history names only `actor_user_id`, the member a write ran as. An
agent's write, a key's and a workflow's ran as a member too, so the record page's
activity could not say "Scout filled this". `source` holds the same
`RecordSource` the record's own `updated_source` holds. Rows written before
this revision stay empty and are shown by their member.

Revision ID: 0433_record_history_source
Revises: 0432_record_last_change_index
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0433_record_history_source"
down_revision: str | Sequence[str] | None = "0432_record_last_change_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "virtual_table_record_history",
        sa.Column(
            "source",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            comment="Who or what made the change, as `RecordSource.stored()`; empty on rows "
            "written before 0431_record_history_source, which name only their member",
        ),
    )


def downgrade() -> None:
    op.drop_column("virtual_table_record_history", "source")
