"""Give a conversation a work status: To do, In progress or Done.

`conversations.work_status` says where the work a chat holds stands, for
everyone who reads it: `todo`, `in_progress` or `done`, or null while nobody has
set one. Whoever may write the thread sets it, as they set its title. The chat
list filters and groups by it, and its board draws one column per status.

The downgrade drops the column and its check; the statuses set are lost.

Revision ID: 0411_conversation_work_status
Revises: 0410_account_confirmation_policy
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision: str = "0411_conversation_work_status"
down_revision: str = "0410_account_confirmation_policy"
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("work_status", sa.String(16), nullable=True))
    op.create_check_constraint(
        op.f("conversations_ck_conversation_work_status_check"),
        "conversations",
        "work_status IN ('todo', 'in_progress', 'done')",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("conversations_ck_conversation_work_status_check"), "conversations", type_="check"
    )
    op.drop_column("conversations", "work_status")
