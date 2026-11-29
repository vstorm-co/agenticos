"""Keep user-sealed browser profile keys independently of sleeping live views.

A profile key cannot be an organization secret: its authentication state belongs
only to one person. Nullable parent references preserve a retryable cleanup
receipt after deletion; the worker erases remote bytes before removing that row.
Existing environments keep their ephemeral behavior until explicitly reopened.
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0387_private_browser_profiles"
down_revision: str = "0386_eval_run_quoted_usd"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "browser_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("connection_id", sa.Uuid(), nullable=True),
        sa.Column("agent_id", sa.Uuid(), nullable=True),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("vault_organization_id", sa.Uuid(), nullable=False),
        sa.Column("vault_user_id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("logical_key", sa.String(64), nullable=False),
        sa.Column("sealed_state", sa.Text(), nullable=False),
        sa.Column("secret_key_version", sa.Integer(), nullable=False),
        sa.Column("invalidated", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "organization_id IS NULL OR organization_id = vault_organization_id",
            name=op.f("browser_profiles_vault_organization_check"),
        ),
        sa.CheckConstraint(
            "user_id IS NULL OR user_id = vault_user_id",
            name=op.f("browser_profiles_vault_user_check"),
        ),
        sa.CheckConstraint(
            "scope IN ('conversation','user','agent')",
            name=op.f("browser_profiles_scope_check"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("browser_profiles_pkey")),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["connection_id"], ["sandbox_connections.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
    )
    op.create_index(
        "browser_profiles_active_scope_idx",
        "browser_profiles",
        ["organization_id", "user_id", "connection_id", "logical_key"],
        unique=True,
        postgresql_where=sa.text("NOT invalidated"),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM browser_profiles)")):
        raise RuntimeError(
            "Forget all browser profiles and drain their remote cleanup jobs before downgrading"
        )
    op.drop_index("browser_profiles_active_scope_idx", table_name="browser_profiles")
    op.drop_table("browser_profiles")
