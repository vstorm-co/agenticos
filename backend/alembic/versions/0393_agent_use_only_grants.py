"""Share an agent for chat without granting configuration access.

Existing read/use/edit grants keep their meaning. The new use_only level is
agent-specific, enforced both by services and PostgreSQL. Downgrading while
such grants exist refuses: no old level represents chat without reading the
configuration, so translating a row would silently widen access or remove it.
Revoke or explicitly replace these grants before an operator rolls back.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0393_agent_use_only_grants"
down_revision: str | None = "0392_mcp_app_approvals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_resource_grant_level", "resource_grants", type_="check")
    op.create_check_constraint(
        "ck_resource_grant_level",
        "resource_grants",
        "level IN ('use_only', 'read', 'use', 'edit', 'edit_data')",
    )
    op.create_check_constraint(
        "ck_resource_grant_use_only_agent",
        "resource_grants",
        "level <> 'use_only' OR resource_type = 'agent'",
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM resource_grants WHERE level = 'use_only'"))
        .scalar()
    ):
        raise RuntimeError(
            "Revoke or explicitly replace agent use_only grants before downgrading; "
            "older levels cannot preserve their authority."
        )
    op.drop_constraint("ck_resource_grant_use_only_agent", "resource_grants", type_="check")
    op.drop_constraint("ck_resource_grant_level", "resource_grants", type_="check")
    op.create_check_constraint(
        "ck_resource_grant_level",
        "resource_grants",
        "level IN ('read', 'use', 'edit', 'edit_data')",
    )
