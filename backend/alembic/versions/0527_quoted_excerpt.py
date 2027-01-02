"""Keep the passage a reply quotes, when the person selected one.

A reply used to quote the start of the answered message, cut at 280 characters.
Selecting a paragraph of a long answer needs that passage stored on the reply:
the source can be regenerated, and the quote still has to name what was meant.

Existing replies stay null and keep quoting the start of the answered message.

Revision ID: 0527_quoted_excerpt
Revises: 0526_watch_check_found_nothing
"""

import sqlalchemy as sa

from alembic import op

revision = "0527_quoted_excerpt"
down_revision = "0526_watch_check_found_nothing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("quoted_excerpt", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("messages", "quoted_excerpt")
