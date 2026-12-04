"""Record when an account's email address was shown to be its own.

`users.email_verified_at`: until it is set, signing in through a provider or the
directory with the same address does not reach the account, and the address
does not pass an invitation limited to its domain.

Backfilled only from evidence the database already holds that whoever holds the
address showed it:

- the account signs in through a provider or the directory;
- one of its sign-ins proved this exact address (a sign-in link or a provider);
- it accepted an invitation addressed to this exact address;
- it completed a change to this exact address.

None of it counts for an account that has both a password and a provider or
directory identity: a provider used to attach itself to any password account with
the same address, so that password may have been set by somebody else. Those
accounts stay unconfirmed, and their next provider sign-in confirms the address
and ends what came before it.

A completed password reset leaves no record, so those accounts confirm the
address with their next sign-in link or reset.

`sessions.sign_in_method`: how the person signed in to open a session. A
sign-in link that confirms an address keeps the account's password only when it
is opened beside a session signed in with that password. Existing sessions have
none recorded.

`users.pending_registration_invitation_id` retains an invitation's identity
until the first address proof settles default placement. It grants no membership
or role and stores no invitation token. Existing accounts have no pending ID.

`users.joins_default_on_confirmation`: an account registered with a password
while the deployment requires confirmed addresses joins the default organization
once its address is confirmed; existing accounts joined at registration and
start false.

Downgrade drops the added columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0409_account_mail_proof"
down_revision: str | None = "0401_run_partial_reason"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("sessions", sa.Column("sign_in_method", sa.String(length=20), nullable=True))
    op.add_column(
        "users", sa.Column("pending_registration_invitation_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        "fk_users_pending_registration_invitation",
        "users",
        "invitations",
        ["pending_registration_invitation_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "users",
        sa.Column(
            "joins_default_on_confirmation",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.execute(
        """
        UPDATE users SET email_verified_at = now()
        WHERE NOT (hashed_password IS NOT NULL AND oauth_provider IS NOT NULL)
          AND (
           oauth_provider IS NOT NULL
           OR EXISTS (
                SELECT 1 FROM sessions s
                WHERE s.user_id = users.id AND lower(s.proved_email) = lower(users.email)
           )
           OR EXISTS (
                SELECT 1 FROM invitations i
                WHERE i.accepted_by_user_id = users.id
                  AND lower(i.email) = lower(users.email)
           )
           OR EXISTS (
                SELECT 1 FROM app_admin_audit_logs a
                WHERE a.action = 'user.email_changed'
                  AND a.target_id = users.id::text
                  AND lower(a.details ->> 'email') = lower(users.email)
           )
          )
        """
    )


def downgrade() -> None:
    op.drop_constraint("fk_users_pending_registration_invitation", "users", type_="foreignkey")
    op.drop_column("users", "pending_registration_invitation_id")

    op.drop_column("users", "joins_default_on_confirmation")
    op.drop_column("sessions", "sign_in_method")
    op.drop_column("users", "email_verified_at")
