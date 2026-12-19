"""Store optional member setup steps, chat handoff and starter model by organization."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0417_member_setup"
down_revision = "0416_routine_access_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("organizations", sa.Column("member_setup", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("organizations", "member_setup")
