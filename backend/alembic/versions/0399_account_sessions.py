"""Remember every refresh token a session spent, bind sign-in links, mark stopped sources.

`session_refresh_history` keeps the hash of each refresh token a session has
rotated away, so a spent token presented again ends the session whichever
generation it is from, and signing out with any token of the chain ends it.
Rows older than the longest a session may live are swept.

`users.magic_link_nonce` names the one sign-in link that may still be used: the
link carries it, using it clears it, and issuing another replaces it.

`event_sources.stopped_at` marks a source stopped because its owner's
credentials were revoked; it resumes only once its credentials are replaced.

No backfill. Downgrade drops the table and both columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0399_account_sessions"
down_revision: str | None = "0398_account_step_up"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "session_refresh_history",
        sa.Column("token_hash", sa.String(length=255), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("spent_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["sessions.id"],
            name=op.f("session_refresh_history_session_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("token_hash", name=op.f("session_refresh_history_pkey")),
    )
    op.create_index(
        op.f("session_refresh_history_session_id_idx"),
        "session_refresh_history",
        ["session_id"],
    )
    op.create_index(
        op.f("session_refresh_history_spent_at_idx"),
        "session_refresh_history",
        ["spent_at"],
    )
    op.add_column("users", sa.Column("magic_link_nonce", sa.String(length=32), nullable=True))
    op.add_column(
        "event_sources", sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("event_sources", "stopped_at")
    op.drop_column("users", "magic_link_nonce")
    op.drop_index(
        op.f("session_refresh_history_spent_at_idx"), table_name="session_refresh_history"
    )
    op.drop_index(
        op.f("session_refresh_history_session_id_idx"), table_name="session_refresh_history"
    )
    op.drop_table("session_refresh_history")
