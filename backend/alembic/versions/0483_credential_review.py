"""Remember that a password changed without revoking what acts as the person.

`users.credential_review_at` is set when a password change or reset leaves API
keys, connected applications, linked chat accounts or automation secrets in place.
The console then shows them to the person once, beside **Revoke all**; revoking or
dismissing the review clears it. Null for every existing account.

Revision ID: 0483_credential_review
Revises: 0482_housekeeping_detail_indexes
Create Date: 2026-12-14
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0483_credential_review"
down_revision: str = "0482_housekeeping_detail_indexes"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("credential_review_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("users", "credential_review_at")
