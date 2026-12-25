"""Join the released rooms schema and the Feishu preview without replaying either.

Both histories already include the Apps tables. Keeping the preview merge in
the graph lets installations with existing bots upgrade without restamping.
"""

revision: str = "0513_merge_feishu_rooms"
down_revision: tuple[str, str] = ("0512_chat_source_rooms", "0500_merge_feishu")
branch_labels: None = None
depends_on: None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
