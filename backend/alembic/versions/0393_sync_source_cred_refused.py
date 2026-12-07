"""Record on a sync source since when its credential was refused.

A revoked or expired credential needs a different action from a transient
error: fix it in the Vault. `last_error` is a sentence for a person and cannot
drive that reliably, so the sync records the refusal in its own column and the
console shows a "fix the credential" line from it.

A timestamp rather than a flag, so the console can say since when; `NULL` means
the credential is fine, and the next sync that authenticates clears it. There is
no backfill: no source has been refused in a structured way yet, so every
existing row is correctly `NULL`.

Downgrade drops the column; the code before this revision keeps the refusal in
`last_error` only.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0393_sync_source_cred_refused"
down_revision: str | None = "0392_mcp_app_approvals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sync_sources",
        sa.Column("credential_refused_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sync_sources", "credential_refused_at")
