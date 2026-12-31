"""Keep one arrangement per dashboard view instead of one per organization.

An arrangement saved before this was always the organization view's, the only
one that could be arranged, so every existing row becomes that view's.
"""

import sqlalchemy as sa

from alembic import op

revision = "0527_dashboard_layout_view"
down_revision = "0526_watch_check_found_nothing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "dashboard_layouts",
        sa.Column("view", sa.String(16), nullable=False, server_default="org"),
    )
    op.drop_constraint("uq_dashboard_layout_user_org", "dashboard_layouts", type_="unique")
    op.create_unique_constraint(
        "uq_dashboard_layout_user_org_view",
        "dashboard_layouts",
        ["user_id", "organization_id", "view"],
    )


def downgrade() -> None:
    # The older schema holds one arrangement, and it is the organization view's.
    op.execute("DELETE FROM dashboard_layouts WHERE view <> 'org'")
    op.drop_constraint("uq_dashboard_layout_user_org_view", "dashboard_layouts", type_="unique")
    op.create_unique_constraint(
        "uq_dashboard_layout_user_org", "dashboard_layouts", ["user_id", "organization_id"]
    )
    op.drop_column("dashboard_layouts", "view")
