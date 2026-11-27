"""Record on each session when the person last proved who they are in it.

Changing the account's email, handing over or deleting an organization, inviting
people, issuing an API key and connecting an application are allowed only within
a few minutes of a sign-in or of the password typed again. A session row is
rotated in place on every refresh, so the time stays the sign-in's own however
long the session lives. No backfill: an existing row's sign-in time is unknown,
so it is null and the person is asked to confirm before their first such action.

Downgrade drops the column; the code before this revision does not ask.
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


def downgrade() -> None:
    op.drop_column("sessions", "authenticated_at")
