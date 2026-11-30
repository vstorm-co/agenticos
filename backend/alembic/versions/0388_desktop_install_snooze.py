"""Keep the desktop invitation's snooze on the account, across devices and organizations.

Existing accounts remain eligible until they dismiss again; browser-local expiry
values are not trusted or imported. The only writer computes fourteen days from
the server clock. This nullable preference contains no credentials.
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0388_desktop_install_snooze"
down_revision: str = "0387_private_browser_profiles"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("desktop_install_snoozed_until", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "desktop_install_snoozed_until")
