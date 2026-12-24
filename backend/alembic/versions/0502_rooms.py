"""Rooms: conversations people share by membership (#3902).

A room is a row in `conversations` with `kind = 'room'`, not a table of its own,
because everything a conversation already has - messages, attachments, search,
read state, mentions, agent runs - is what a room needs too; a second table
would have meant teaching each of those a second kind of parent. `kind` has a
constant default, so Postgres adds it without rewriting the table and every
existing row is an ordinary `chat` from the start, with no backfill.

`description` and `visibility` are null on every chat. The CHECK ties a
visibility to rooms alone, and a room to a name and to no project: every path
that reads a project's chats would otherwise show the room to the project's
members, and the project's own room is a later change (#3901). The partial
unique index covers open rooms alone. Private titles must not be discoverable
through name conflicts, even when changing a room's visibility.

`conversation_members` is who is in a room. Its key to the room includes the
organization, as `fk_conversation_source` does, so a member row cannot point at
another organization's room. A room has no `user_id`; its `owner` members manage
it, so deleting the account that created it leaves the room to the others.
`joined_at` is `clock_timestamp()` rather than `now()`, as `0462_fill_write_time`
explains: a creator and the people named with them join in one transaction, and
who joined first decides who inherits a room its last owner leaves.

The downgrade deletes every room first: without `kind` they would read as
ownerless chats, and without their members nobody could reach them. It refuses
where a run, a dataset case or anything written from one quotes a room: those
outlive it, and only the columns dropped here keep them from people outside it.

Revision ID: 0502_rooms
Revises: 0501_user_calendar_presence
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0502_rooms"
down_revision: str | None = "0501_user_calendar_presence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Retention clears agent_runs.conversation_id without removing the model input.
    op.add_column(
        "dataset_cases",
        sa.Column("from_room", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "dataset_cases", sa.Column("generated_room_ids", postgresql.ARRAY(sa.Uuid()), nullable=True)
    )
    for table in (
        "agent_runs",
        "case_proposals",
        "authoring_requests",
        "spec_proposal_batches",
        "skill_proposals",
        "context_proposals",
        "improvement_search_variants",
        "skill_checks",
        "eval_runs",
    ):
        op.add_column(
            table,
            sa.Column("source_room_ids", postgresql.ARRAY(sa.Uuid()), nullable=True),
        )
    op.add_column("agent_runs", sa.Column("room_prompt_id", sa.Uuid(), nullable=True))
    op.create_index(
        "ix_agent_runs_room_prompt_id",
        "agent_runs",
        ["room_prompt_id"],
        postgresql_where=sa.text("room_prompt_id IS NOT NULL"),
    )
    op.create_foreign_key(
        "fk_agent_run_room_prompt",
        "agent_runs",
        "messages",
        ["room_prompt_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "agent_runs",
        sa.Column("was_in_room", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "conversations",
        sa.Column("kind", sa.String(length=16), server_default="chat", nullable=False),
    )
    op.add_column(
        "conversations",
        sa.Column("room_post_bytes", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.add_column(
        "conversations",
        sa.Column(
            "room_creator_id",
            sa.UUID(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "conversations_room_creator_user_idx",
        "conversations",
        ["room_creator_id"],
        postgresql_where=sa.text("room_creator_id IS NOT NULL"),
    )
    op.create_index(
        "conversations_room_creator_idx",
        "conversations",
        ["organization_id", "room_creator_id"],
        postgresql_where=sa.text("kind = 'room'"),
    )
    op.create_index(
        "conversations_room_storage_idx",
        "conversations",
        ["organization_id"],
        postgresql_where=sa.text("room_post_bytes > 0"),
    )
    op.add_column("conversations", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("conversations", sa.Column("visibility", sa.String(length=16), nullable=True))
    op.create_check_constraint(
        "ck_conversation_kind", "conversations", "kind IN ('chat', 'room', 'direct')"
    )
    op.create_check_constraint(
        "ck_conversation_room_shape",
        "conversations",
        "(kind = 'room') = (visibility IS NOT NULL)"
        " AND (kind <> 'room' OR (title IS NOT NULL AND project_id IS NULL))"
        " AND (visibility IS NULL OR visibility IN ('open', 'private'))",
    )
    op.create_index(
        "uq_conversation_room_name",
        "conversations",
        ["organization_id", sa.text("lower(title)")],
        unique=True,
        postgresql_where=sa.text("kind = 'room' AND visibility = 'open'"),
    )

    op.create_table(
        "conversation_members",
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("muted", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "joined_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.CheckConstraint("role IN ('owner', 'member')", name="ck_conversation_member_role"),
        sa.ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["conversations.organization_id", "conversations.id"],
            name="fk_conversation_member_room",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("conversation_id", "user_id"),
    )
    op.create_index(
        "ix_conversation_members_user_org",
        "conversation_members",
        ["user_id", "organization_id"],
    )


_QUOTES_A_ROOM = {
    "agent_runs": "was_in_room OR cardinality(source_room_ids) > 0",
    "dataset_cases": "from_room OR cardinality(generated_room_ids) > 0",
    **dict.fromkeys(
        (
            "case_proposals",
            "authoring_requests",
            "spec_proposal_batches",
            "skill_proposals",
            "context_proposals",
            "improvement_search_variants",
            "skill_checks",
            "eval_runs",
        ),
        "cardinality(source_room_ids) > 0",
    ),
}


def downgrade() -> None:
    quoting = [
        table
        for table, quotes in _QUOTES_A_ROOM.items()
        if op.get_bind().scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table} WHERE {quotes})"))
    ]
    if quoting:
        raise RuntimeError(
            f"What was said in rooms is quoted in {', '.join(quoting)}, which the version "
            "before 0502_rooms would show to people outside them. Restore a backup taken "
            "before the upgrade instead of downgrading."
        )
    op.drop_constraint("fk_agent_run_room_prompt", "agent_runs", type_="foreignkey")
    op.drop_index("ix_agent_runs_room_prompt_id", table_name="agent_runs")
    op.drop_column("agent_runs", "room_prompt_id")
    op.drop_column("dataset_cases", "from_room")
    op.drop_column("dataset_cases", "generated_room_ids")
    op.drop_column("eval_runs", "source_room_ids")
    op.drop_column("skill_checks", "source_room_ids")
    op.drop_column("improvement_search_variants", "source_room_ids")
    op.drop_column("context_proposals", "source_room_ids")
    op.drop_column("skill_proposals", "source_room_ids")
    op.drop_column("spec_proposal_batches", "source_room_ids")
    op.drop_column("authoring_requests", "source_room_ids")
    op.drop_column("case_proposals", "source_room_ids")
    op.drop_column("agent_runs", "source_room_ids")
    op.drop_column("agent_runs", "was_in_room")
    op.drop_index("ix_conversation_members_user_org", table_name="conversation_members")
    op.drop_table("conversation_members")
    op.execute("DELETE FROM conversations WHERE kind <> 'chat'")
    op.drop_index("uq_conversation_room_name", table_name="conversations")
    op.drop_constraint("ck_conversation_room_shape", "conversations", type_="check")
    op.drop_constraint("ck_conversation_kind", "conversations", type_="check")
    op.drop_index("conversations_room_storage_idx", table_name="conversations")
    op.drop_column("conversations", "room_post_bytes")
    op.drop_index("conversations_room_creator_idx", table_name="conversations")
    op.drop_index("conversations_room_creator_user_idx", table_name="conversations")
    op.drop_column("conversations", "room_creator_id")
    op.drop_column("conversations", "visibility")
    op.drop_column("conversations", "description")
    op.drop_column("conversations", "kind")
