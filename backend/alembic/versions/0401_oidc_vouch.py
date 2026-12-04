"""The OIDC provider's usernames, and a chat account's refusal to be linked by them (#3736).

`oidc_usernames` holds each `preferred_username` an OIDC sign-in carried,
exactly as sent, and the one account it names. A Matrix sender is linked by it, and
the homeserver binds `@alice` to the first person who registered as `alice` for
good - so a name never moves to a second account. A second account presenting
it, or its holder presenting another name, leaves the row with no account: that
name links nobody again. `ON DELETE SET NULL` for the same reason: a deleted
account's Matrix account still exists.

`channel_identities.vouch_declined` marks an account its owner unlinked, so the
next message does not link it again behind their back. Backfilled for every
identity unlinked before this migration: one with no account and an
`updated_at` was linked once - every update of an identity sets `user_id` - and
an unlink made then must hold too. One never linked has no `updated_at`.

`channel_identities.vouch_declined_everywhere` marks an unlink made on the
homeserver the operator maps, which also holds under the account's other
homeserver URLs. Not backfilled: no homeserver was mapped before this migration.

`channel_identities.vouched_username` names the username a vouch linked an
identity by, so the link can be undone when a second account presents it.

Names are not backfilled: they arrive as people sign in. Downgrade drops all four.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0401_oidc_vouch"
down_revision: str | None = "0408_skill_improvement_search"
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
    op.execute(
        "UPDATE channel_identities SET vouch_declined = true "
        "WHERE user_id IS NULL AND updated_at IS NOT NULL"
    )
    op.add_column(
        "channel_identities",
        sa.Column(
            "vouch_declined_everywhere", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
    )
    op.add_column(
        "channel_identities",
        sa.Column("vouched_username", sa.String(length=255), nullable=True),
    )
    op.create_index(
        op.f("channel_identities_vouched_username_idx"),
        "channel_identities",
        ["vouched_username"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("channel_identities_vouched_username_idx"), table_name="channel_identities")
    op.drop_column("channel_identities", "vouched_username")
    op.drop_column("channel_identities", "vouch_declined_everywhere")
    op.drop_column("channel_identities", "vouch_declined")
    op.drop_table("oidc_usernames")
