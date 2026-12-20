"""Opt-in organization MCP identity and deployment signing keys.

Revision ID: 0498_mcp_identity
Revises: 0497_interactions_model_api
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0498_mcp_identity"
down_revision = "0497_interactions_model_api"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mcp_connections",
        sa.Column("send_identity", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_check_constraint(
        "ck_mcp_connections_send_identity_scope",
        "mcp_connections",
        "NOT send_identity OR (scope = 'org' AND purpose = 'mcp')",
    )
    op.create_table(
        "mcp_identity_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("public_jwk", postgresql.JSONB(), nullable=False),
        sa.Column("sealed_private_key", sa.Text(), nullable=False),
        sa.Column("secret_key_version", sa.Integer(), nullable=False),
        sa.Column("active_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("publish_until", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "app_admin_audit_logs_mcp_identity_run_idx",
        "app_admin_audit_logs",
        ["organization_id", "target_id", sa.text("(details ->> 'run')")],
        postgresql_where=sa.text("action = 'mcp_connection.identity_sent'"),
    )


def downgrade() -> None:
    op.drop_index("app_admin_audit_logs_mcp_identity_run_idx", table_name="app_admin_audit_logs")
    op.drop_table("mcp_identity_keys")
    op.drop_constraint("ck_mcp_connections_send_identity_scope", "mcp_connections", type_="check")
    op.drop_column("mcp_connections", "send_identity")
