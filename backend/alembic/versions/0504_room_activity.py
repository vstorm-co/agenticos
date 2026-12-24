"""Give rooms what people keep and plan beside their messages.

Marks (pins and decisions), polls and their votes, posts waiting for their hour and
voice calls. A task board may belong to a room, and a task remembers the message it
was made from. `direct_key` makes a private room of two one conversation however many
times either opens it.

Revision ID: 0504_room_activity
Revises: 0503_room_message_removal
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0504_room_activity"
down_revision: str | None = "0503_room_message_removal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NOW = sa.text("clock_timestamp()")
_SCOPES = "scope_kind IN ('private', 'agent', 'project', 'group', 'organization'{room})"


def _ref(column: str, target: str, *, ondelete: str = "CASCADE", **options: bool) -> sa.Column:
    return sa.Column(column, sa.Uuid(), sa.ForeignKey(target, ondelete=ondelete), **options)


def _at(column: str) -> sa.Column:
    return sa.Column(column, sa.DateTime(timezone=True), nullable=False, server_default=_NOW)


def upgrade() -> None:
    op.create_table(
        "room_marks",
        _ref("message_id", "messages.id", primary_key=True),
        sa.Column("kind", sa.String(16), primary_key=True),
        _ref("conversation_id", "conversations.id", nullable=False),
        sa.Column("text", sa.String(500), nullable=False),
        _ref("marked_by", "users.id", ondelete="SET NULL", nullable=True),
        _at("created_at"),
        sa.CheckConstraint("kind IN ('pin', 'decision')", name="ck_room_mark_kind"),
    )
    op.create_index("ix_room_marks_room", "room_marks", ["conversation_id", "created_at"])
    op.create_index("room_marks_marked_by_idx", "room_marks", ["marked_by"])

    op.create_table(
        "room_polls",
        _ref("message_id", "messages.id", primary_key=True),
        _ref("conversation_id", "conversations.id", nullable=False),
        sa.Column("question", sa.String(300), nullable=False),
        sa.Column("options", postgresql.ARRAY(sa.String(200)), nullable=False),
        sa.Column("multiple", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        _at("created_at"),
    )
    op.create_index("ix_room_polls_room", "room_polls", ["conversation_id", "created_at"])
    op.create_table(
        "room_poll_votes",
        _ref("message_id", "room_polls.message_id", primary_key=True),
        _ref("user_id", "users.id", primary_key=True),
        sa.Column("choice", sa.SmallInteger(), primary_key=True, autoincrement=False),
    )
    op.create_index("room_poll_votes_user_id_idx", "room_poll_votes", ["user_id"])

    op.create_table(
        "room_scheduled_posts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _ref("organization_id", "organizations.id", nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        _ref("author_id", "users.id", nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "mentioned_ids",
            postgresql.ARRAY(sa.Uuid()),
            nullable=False,
            server_default=sa.text("'{}'::uuid[]"),
        ),
        sa.Column("send_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("refusal", sa.String(300), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["conversations.organization_id", "conversations.id"],
            ondelete="CASCADE",
            name="fk_room_scheduled_post_room",
        ),
    )
    op.create_index(
        "ix_room_scheduled_posts_author", "room_scheduled_posts", ["author_id", "conversation_id"]
    )
    op.create_index(
        "room_scheduled_posts_conversation_id_idx", "room_scheduled_posts", ["conversation_id"]
    )

    op.create_table(
        "room_calls",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _ref("conversation_id", "conversations.id", nullable=False),
        sa.Column(
            "participant_ids",
            postgresql.ARRAY(sa.Uuid()),
            nullable=False,
            server_default=sa.text("'{}'::uuid[]"),
        ),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        _at("started_at"),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_room_call_live",
        "room_calls",
        ["conversation_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )

    op.add_column("conversations", sa.Column("direct_key", sa.String(73), nullable=True))
    op.create_check_constraint(
        "ck_conversation_direct",
        "conversations",
        "direct_key IS NULL OR (kind = 'room' AND visibility = 'private')",
    )
    op.create_index(
        "uq_conversation_direct_key",
        "conversations",
        ["organization_id", "direct_key"],
        unique=True,
        postgresql_where=sa.text("direct_key IS NOT NULL"),
    )

    op.drop_constraint("ck_task_board_scope", "task_boards", type_="check")
    op.create_check_constraint(
        "ck_task_board_scope", "task_boards", _SCOPES.format(room=", 'room'")
    )
    op.add_column(
        "task_links",
        _ref("room_message_id", "messages.id", ondelete="SET NULL", nullable=True),
    )
    op.create_index("task_links_room_message_id_idx", "task_links", ["room_message_id"])


def downgrade() -> None:
    op.drop_column("task_links", "room_message_id")
    # A room's board has no scope the older check admits. Its table goes with it:
    # left behind it would be an ordinary one, showing the room's words to whoever
    # may open the organization's tables.
    op.execute(
        "DELETE FROM virtual_tables USING task_boards"
        " WHERE task_boards.table_id = virtual_tables.id AND task_boards.scope_kind = 'room'"
    )
    op.drop_constraint("ck_task_board_scope", "task_boards", type_="check")
    op.create_check_constraint("ck_task_board_scope", "task_boards", _SCOPES.format(room=""))
    op.drop_column("conversations", "direct_key")
    op.drop_table("room_calls")
    op.drop_table("room_scheduled_posts")
    op.drop_table("room_poll_votes")
    op.drop_table("room_polls")
    op.drop_table("room_marks")
