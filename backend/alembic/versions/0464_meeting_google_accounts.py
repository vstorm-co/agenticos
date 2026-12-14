"""One isolated Google Meet account per organization.

The meeting remembers which connection the sender chose. It survives removal as
an inert identifier so that a queued bot cannot use a later administrator's login.
Disconnecting deletes the sealed sign-in. Downgrading forgets all such sign-ins.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0464_meeting_google_accounts"
down_revision: str | None = "0463_meetings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "meeting_google_accounts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("sealed_state", sa.Text(), nullable=False),
        sa.Column("secret_key_version", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("meeting_google_accounts_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("meeting_google_accounts_pkey")),
        sa.UniqueConstraint(
            "organization_id", name=op.f("meeting_google_accounts_organization_id_key")
        ),
    )
    op.add_column("meetings", sa.Column("google_account_id", sa.UUID(), nullable=True))
    op.create_check_constraint(
        "ck_meetings_google_account",
        "meetings",
        "google_account_id IS NULL OR (platform = 'google_meet' AND NOT signed_in)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_meetings_google_account", "meetings", type_="check")
    op.drop_column("meetings", "google_account_id")
    op.drop_table("meeting_google_accounts")
