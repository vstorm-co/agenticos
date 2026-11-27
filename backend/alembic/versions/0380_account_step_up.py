"""Record when a session last proved who it is, and name each staged email change.

`sessions.authenticated_at`: changing the account's email, handing over or
deleting an organization, inviting people, issuing an API key and connecting an
application are allowed only within a few minutes of a sign-in or of the
password typed again. A session row is rotated in place on every refresh, so the
time stays the sign-in's own however long the session lives. No backfill: an
existing row's sign-in time is unknown, so it is null and the person is asked to
confirm before their first such action.

`users.email_change_nonce`: the link that confirms a requested address change
and the link the current address gets to cancel it both name the request they
were minted for, so neither works for a later one, even to the same address. A
change already staged has none, and its link still confirms it as before.

Downgrade drops both columns; the code before this revision neither asks nor
names a request.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0380_account_step_up"
down_revision: str | None = "0374_case_from_conversation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sessions", sa.Column("authenticated_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("users", sa.Column("email_change_nonce", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "email_change_nonce")
    op.drop_column("sessions", "authenticated_at")
