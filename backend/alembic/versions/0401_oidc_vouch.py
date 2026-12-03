"""The OIDC provider's usernames, and a chat account's refusal to be linked by them (#3736).

`oidc_usernames` holds each `preferred_username` an OIDC sign-in carried,
lower-cased, and the one account it names. A Matrix sender is linked by it, and
the homeserver binds `@alice` to the first person who registered as `alice` for
good - so a name never moves to a second account. A second account presenting
it, or its holder presenting another name, leaves the row with no account: that
name links nobody again. `ON DELETE SET NULL` for the same reason: a deleted
account's Matrix account still exists.

`channel_identities.vouch_declined` marks an account its owner unlinked, so the
next message does not link it again behind their back.

No backfill: names arrive as people sign in. Downgrade drops both.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0401_oidc_vouch"
down_revision: str | None = "0400_sync_manual_schedule"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "oidc_usernames",
        sa.Column("username", sa.String(length=255), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("oidc_usernames_user_id_fkey"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("username", name=op.f("oidc_usernames_pkey")),
        sa.UniqueConstraint("user_id", name=op.f("oidc_usernames_user_id_key")),
    )
    op.add_column(
        "channel_identities",
        sa.Column("vouch_declined", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("channel_identities", "vouch_declined")
    op.drop_table("oidc_usernames")
