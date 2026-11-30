"""Let a deployment require confirmed email addresses.

`deployment_settings.email_confirmation_required`: off by default and for every
existing deployment, so an upgrade refuses nobody. An administrator turns it on.

Downgrade drops the added column.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0397_account_confirmation_policy"
down_revision: str | None = "0396_account_mail_proof"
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


def downgrade() -> None:
    op.drop_column("deployment_settings", "email_confirmation_required")
