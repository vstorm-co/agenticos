"""Record the web apps agents show from their sandboxes, one host each (#3184).

The preview proxy reads its authority from these rows. A partial unique index
keeps one open preview per workspace, because sandboxd keeps one registration
per session. The conversation and workspace are bound to the row's organization
by composite foreign keys, which gives `agent_workspaces` an
`(organization_id, id)` key to point at.

Revision ID: 0518_sandbox_previews
Revises: 0517_mcp_identity
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0518_sandbox_previews"
down_revision: str | None = "0517_mcp_identity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_agent_workspace_org_id", "agent_workspaces", ["organization_id", "id"]
    )
    op.create_table(
        "sandbox_previews",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("remote_id", sa.String(128), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(2048), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('starting', 'ready', 'stopped', 'expired', 'error', 'closed')",
            name=op.f("sandbox_previews_state_check"),
        ),
        sa.CheckConstraint("port BETWEEN 1 AND 65535", name=op.f("sandbox_previews_port_check")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("sandbox_previews_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["conversations.organization_id", "conversations.id"],
            name="fk_sandbox_preview_conversation_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "agent_workspace_id"],
            ["agent_workspaces.organization_id", "agent_workspaces.id"],
            name="fk_sandbox_preview_workspace_tenant",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"],
            ["users.id"],
            name=op.f("sandbox_previews_created_by_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("sandbox_previews_pkey")),
    )
    op.create_index(
        op.f("sandbox_previews_organization_id_idx"), "sandbox_previews", ["organization_id"]
    )
    op.create_index(
        op.f("sandbox_previews_conversation_id_idx"), "sandbox_previews", ["conversation_id"]
    )
    op.create_index(
        "uq_sandbox_preview_open_workspace",
        "sandbox_previews",
        ["agent_workspace_id"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("sandbox_previews")
    op.drop_constraint("uq_agent_workspace_org_id", "agent_workspaces", type_="unique")
