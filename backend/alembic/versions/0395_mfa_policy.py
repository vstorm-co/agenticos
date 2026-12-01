"""Add opt-in MFA policies and bind MFA proof to the session that passed it."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0395_mfa_policy"
down_revision: str | None = "0394_user_totp"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("deployment_settings", "organizations"):
        op.add_column(
            table, sa.Column("require_mfa", sa.Boolean(), server_default=sa.false(), nullable=False)
        )
    op.add_column("sessions", sa.Column("mfa_method", sa.String(8), nullable=True))
    op.add_column(
        "users", sa.Column("oidc_mfa_verified_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("users", "oidc_mfa_verified_at")
    op.drop_column("sessions", "mfa_method")
    op.drop_column("organizations", "require_mfa")
    op.drop_column("deployment_settings", "require_mfa")
