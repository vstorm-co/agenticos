"""Remember the OIDC provider's username, so a Matrix sender can be linked by it (#3736).

On a homeserver that signs in only through this deployment's provider, with the
localpart imported from `preferred_username`, `@alice:example.org` is whoever
signs in as `alice`. `users.oidc_username` holds that claim, lower-cased, from
the last OIDC sign-in; unique, because a vouch has to name one person.
`oauth_id` is the provider's `sub`, a different claim, so it was not reused.

No backfill: the column fills as people sign in. Downgrade drops it.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0401_users_oidc_username"
down_revision: str | None = "0400_sync_manual_schedule"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("oidc_username", sa.String(length=255), nullable=True))
    op.create_index(op.f("users_oidc_username_idx"), "users", ["oidc_username"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("users_oidc_username_idx"), table_name="users")
    op.drop_column("users", "oidc_username")
