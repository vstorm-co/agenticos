"""Custom roles: an organization's own named sets of permissions.

The six built-in roles stay in code. A custom role is a row in `custom_roles`,
and everything that names a role - a membership, an invitation, a directory or
Discord mapping and the deployment's default role - can now point at one by id.
Each of those keeps its `role` string and carries `custom` while it holds a
custom role, with a CHECK that the two agree, so every reader that only knows
the string sees a role that grants nothing rather than somebody else's.

The references are `ON DELETE RESTRICT`: the database itself refuses to delete
a role that is still held, offered in a pending invitation, handed out by a
mapping or given to new accounts, which is the product rule rather than a check
a code path could forget.

Directory and Discord mappings gain `priority`. When one person matches several
mappings, the built-in precedence (Admin before Builder before ... Viewer)
decided; a custom role has no place in that order, so the highest priority wins
first and the precedence breaks ties. Existing mappings get 0 and behave as
before.

No data moves: nothing holds a custom role until somebody creates one.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0495_custom_roles"
down_revision: str | None = "0494_create_permissions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, CHECK name as the models declare it, condition)
_HOLDERS = (
    (
        "organization_members",
        "ck_org_member_custom_role",
        "(role = 'custom') = (custom_role_id IS NOT NULL)",
    ),
    (
        "invitations",
        "ck_invitation_custom_role",
        "(role = 'custom') = (custom_role_id IS NOT NULL)",
    ),
    (
        "directory_group_mappings",
        "ck_directory_mapping_custom_role",
        "(role = 'custom') = (custom_role_id IS NOT NULL)",
    ),
    (
        "discord_role_mappings",
        "ck_discord_role_mapping_custom_role",
        "(role IS NOT DISTINCT FROM 'custom') = (custom_role_id IS NOT NULL)",
    ),
)
_PRIORITISED = ("directory_group_mappings", "discord_role_mappings")


def upgrade() -> None:
    op.create_table(
        "custom_roles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("permissions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("custom_roles_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("custom_roles_created_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("custom_roles_pkey")),
    )
    op.create_index(
        "uq_custom_role_org_name",
        "custom_roles",
        ["organization_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_index(op.f("custom_roles_organization_id_idx"), "custom_roles", ["organization_id"])

    for table, check, condition in _HOLDERS:
        op.add_column(table, sa.Column("custom_role_id", sa.UUID(), nullable=True))
        op.create_index(op.f(f"{table}_custom_role_id_idx"), table, ["custom_role_id"])
        op.create_foreign_key(
            op.f(f"{table}_custom_role_id_fkey"),
            table,
            "custom_roles",
            ["custom_role_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        op.create_check_constraint(op.f(f"{table}_{check}_check"), table, condition)

    for table in _PRIORITISED:
        op.add_column(
            table,
            sa.Column("priority", sa.Integer(), server_default="0", nullable=False),
        )

    op.add_column(
        "deployment_settings",
        sa.Column("default_organization_custom_role_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        op.f("deployment_settings_default_organization_custom_role_id_fkey"),
        "deployment_settings",
        "custom_roles",
        ["default_organization_custom_role_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("deployment_settings_default_custom_role_check"),
        "deployment_settings",
        "(default_organization_role = 'custom') = "
        "(default_organization_custom_role_id IS NOT NULL)",
    )


def downgrade() -> None:
    # A database holding custom roles cannot go back: the string `custom` would
    # be a role every older reader resolves to nothing, silently stripping
    # access from whoever holds it.
    held = op.get_bind().scalar(sa.text("SELECT count(*) FROM custom_roles"))
    if held:
        raise RuntimeError(
            f"{held} custom role(s) exist. Move every member, invitation, mapping and the "
            "deployment default to a built-in role and delete the custom roles before "
            "downgrading."
        )
    op.drop_constraint(op.f("deployment_settings_default_custom_role_check"), "deployment_settings")
    op.drop_constraint(
        op.f("deployment_settings_default_organization_custom_role_id_fkey"),
        "deployment_settings",
        type_="foreignkey",
    )
    op.drop_column("deployment_settings", "default_organization_custom_role_id")
    for table in _PRIORITISED:
        op.drop_column(table, "priority")
    for table, check, _condition in reversed(_HOLDERS):
        op.drop_constraint(op.f(f"{table}_{check}_check"), table)
        op.drop_constraint(op.f(f"{table}_custom_role_id_fkey"), table, type_="foreignkey")
        op.drop_index(op.f(f"{table}_custom_role_id_idx"), table_name=table)
        op.drop_column(table, "custom_role_id")
    op.drop_index("uq_custom_role_org_name", table_name="custom_roles")
    op.drop_index(op.f("custom_roles_organization_id_idx"), table_name="custom_roles")
    op.drop_table("custom_roles")
