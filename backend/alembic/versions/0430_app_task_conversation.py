"""An App task's conversation, for the agents an App runs (#3898).

An App's action may now run an existing agent instead of a workflow. Every agent run
of one task continues one conversation, so the agent reads what was said and answered
before; the task names that conversation. Null until the task's first agent run, and
set null when the conversation is deleted, which the next run opens again.

Revision ID: 0430_app_task_conversation
Revises: 0429_document_parser_readers
Create Date: 2026-12-10
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0430_app_task_conversation"
down_revision: str = "0429_document_parser_readers"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column("app_tasks", sa.Column("conversation_id", sa.UUID(), nullable=True))
    op.create_index(
        op.f("app_tasks_conversation_id_idx"), "app_tasks", ["conversation_id"], unique=False
    )
    op.create_foreign_key(
        op.f("app_tasks_conversation_id_fkey"),
        "app_tasks",
        "conversations",
        ["conversation_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("app_tasks_conversation_id_fkey"), "app_tasks", type_="foreignkey")
    op.drop_index(op.f("app_tasks_conversation_id_idx"), table_name="app_tasks")
    op.drop_column("app_tasks", "conversation_id")
