"""Store optional upload quotas per project, conversation and knowledge base.

Existing deployments have no aggregate upload quotas until an administrator
sets them. Changing a quota never rewrites or removes existing files.

Revision ID: 0463_file_storage_limits
Revises: 0462_fill_write_time
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0463_file_storage_limits"
down_revision: str = "0462_fill_write_time"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "deployment_settings", sa.Column("max_project_files_mb", sa.Integer(), nullable=True)
    )
    op.add_column(
        "deployment_settings", sa.Column("max_chat_files_mb", sa.Integer(), nullable=True)
    )
    op.add_column(
        "deployment_settings", sa.Column("max_knowledge_base_files_mb", sa.Integer(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("deployment_settings", "max_knowledge_base_files_mb")
    op.drop_column("deployment_settings", "max_chat_files_mb")
    op.drop_column("deployment_settings", "max_project_files_mb")
