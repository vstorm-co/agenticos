"""Let a deployment require confirmed email addresses.

`deployment_settings.email_confirmation_required`: off by default and for every
existing deployment, so an upgrade refuses nobody. An administrator turns it on.

`users.pre_confirmation_cutoff`: when a first confirmation of the address ended
what came before it. What the account set up earlier is listed for its owner
until they close the review. Existing accounts have none.

Downgrade drops the added columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0410_account_confirmation_policy"
down_revision: str | None = "0409_account_mail_proof"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "deployment_settings",
        sa.Column(
            "email_confirmation_required",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "users",
        sa.Column("pre_confirmation_cutoff", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "pre_confirmation_cutoff")
    op.drop_column("deployment_settings", "email_confirmation_required")
