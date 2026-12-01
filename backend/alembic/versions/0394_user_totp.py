"""Store each member's TOTP enrollment and consumed-code state.

Existing users have no factor. The seed is a user-bound vault envelope and
recovery codes are stored as hashes. A single user row serializes changes to
the factor and consumption of both types of code.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0394_user_totp"
down_revision: str | None = "0393_agent_use_only_grants"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("totp_secret", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("totp_secret_key_version", sa.Integer(), nullable=True))
    op.add_column("users", sa.Column("totp_last_step", sa.BigInteger(), nullable=True))
    op.add_column("users", sa.Column("totp_recovery_hashes", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "totp_recovery_hashes")
    op.drop_column("users", "totp_last_step")
    op.drop_column("users", "totp_secret_key_version")
    op.drop_column("users", "totp_secret")
