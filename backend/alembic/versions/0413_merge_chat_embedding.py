"""Join the published embedding-price and Google Chat migration histories.

Both revisions were applied downstream. Keep their IDs and shared parent so
each database applies the missing sibling before Alembic joins the heads.
"""

revision: str = "0413_merge_chat_embedding"
down_revision: tuple[str, ...] = ("0400_embedding_endpoint_price", "0401_google_chat_channel")
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
