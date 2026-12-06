"""Join the scoped memory and current release histories.

Both notification revisions preserve the sibling's event type if installed,
including on downgrade. This revision only joins the two Alembic heads.
"""

revision: str = "0414_merge_memory_and_chat"
down_revision: tuple[str, ...] = ("0413_merge_chat_embedding", "0378_memory_claim_supersedes_idx")
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
