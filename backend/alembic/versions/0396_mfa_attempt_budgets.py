"""Persist independent account-bound TOTP and recovery failure budgets."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0396_mfa_attempt_budgets"
down_revision: str | None = "0395_mfa_policy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_mfa_attempts",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("totp_failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("recovery_failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("totp_locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recovery_locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("totp_failures BETWEEN 0 AND 100", name="ck_mfa_totp_failures"),
        sa.CheckConstraint("recovery_failures BETWEEN 0 AND 100", name="ck_mfa_recovery_failures"),
        sa.CheckConstraint(
            "(totp_failures = 100) = (totp_locked_at IS NOT NULL)", name="ck_mfa_totp_lock"
        ),
        sa.CheckConstraint(
            "(recovery_failures = 100) = (recovery_locked_at IS NOT NULL)",
            name="ck_mfa_recovery_lock",
        ),
    )


def downgrade() -> None:
    # A writer finishing while DROP waits must be visible to the refusal check.
    op.get_bind().execute(sa.text("LOCK TABLE user_mfa_attempts IN ACCESS EXCLUSIVE MODE"))
    if (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT 1 FROM user_mfa_attempts "
                "WHERE totp_failures > 0 OR recovery_failures > 0 LIMIT 1"
            )
        )
        .first()
    ):
        raise RuntimeError(
            "MFA failure budgets are not empty. Review the affected accounts and use "
            "the operator mfa-unlock command before downgrading; dropping them would "
            "silently restore exhausted verification attempts."
        )
    op.drop_table("user_mfa_attempts")
