"""Give every shared organization a Global room holding all of its members.

`is_global` marks the one room of an organization that people join with the
organization and leave with it. Organizations that already exist get theirs here,
with everybody in it and their owners owning it. A personal organization gets one
when a second person joins, or here where one already has.

Revision ID: 0505_global_room
Revises: 0504_room_activity
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0505_global_room"
down_revision: str | None = "0504_room_activity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("is_global", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_check_constraint(
        "ck_conversation_global",
        "conversations",
        "NOT is_global OR (kind = 'room' AND visibility = 'open' AND NOT is_archived)",
    )
    op.create_index(
        "uq_conversation_global",
        "conversations",
        ["organization_id"],
        unique=True,
        postgresql_where=sa.text("is_global"),
    )
    # An open room may already be called Global, and open names are unique.
    op.execute(
        """
        INSERT INTO conversations (id, organization_id, kind, title, visibility, is_global, is_archived)
        SELECT gen_random_uuid(), o.id, 'room', free.name, 'open', true, false
        FROM organizations o
        CROSS JOIN LATERAL (
            SELECT CASE WHEN n = 1 THEN 'Global' ELSE 'Global ' || n END AS name
            FROM generate_series(1, 1000) AS n
            WHERE NOT EXISTS (
                SELECT 1 FROM conversations c
                WHERE c.organization_id = o.id AND c.kind = 'room' AND c.visibility = 'open'
                  AND lower(c.title) = CASE WHEN n = 1 THEN 'global' ELSE 'global ' || n END
            )
            ORDER BY n
            LIMIT 1
        ) AS free
        WHERE NOT o.is_personal
           OR (SELECT count(*) FROM organization_members m WHERE m.organization_id = o.id) > 1
        """
    )
    op.execute(
        """
        INSERT INTO conversation_members (organization_id, conversation_id, user_id, role)
        SELECT m.organization_id, c.id, m.user_id,
               CASE WHEN m.role = 'owner' THEN 'owner' ELSE 'member' END
        FROM conversations c
        JOIN organization_members m ON m.organization_id = c.organization_id
        WHERE c.is_global
        """
    )


def downgrade() -> None:
    # It stays as an ordinary open room, with what people wrote in it.
    op.drop_index("uq_conversation_global", table_name="conversations")
    op.drop_constraint("ck_conversation_global", "conversations", type_="check")
    op.drop_column("conversations", "is_global")
