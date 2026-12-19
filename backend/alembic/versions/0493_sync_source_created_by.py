"""Record who bound a knowledge source to its organization account.

A sync used to mint the account token by organization and connection id alone
(#3944 / F-971). Saving asked whether the saver may use the account; every later
sync did not. The creator is stored so the worker can rebuild their context and
ask again. Existing rows stay NULL and keep the old path until someone rebinds
them; new creates and clones always set the column.

Revision ID: 0493_sync_source_created_by
Revises: 0492_drop_departed_member_grants
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0493_sync_source_created_by"
down_revision: str | None = "0492_drop_departed_member_grants"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sync_sources",
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "sync_sources",
        sa.Column(
            "legacy_account_binding", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.execute(
        "UPDATE sync_sources SET legacy_account_binding = true "
        "WHERE config ->> 'connection_id' IS NOT NULL"
    )
    op.create_foreign_key(
        op.f("sync_sources_created_by_user_id_fkey"),
        "sync_sources",
        "users",
        ["created_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("sync_sources_created_by_user_id_fkey"), "sync_sources", type_="foreignkey"
    )
    op.drop_column("sync_sources", "legacy_account_binding")
    op.drop_column("sync_sources", "created_by_user_id")
