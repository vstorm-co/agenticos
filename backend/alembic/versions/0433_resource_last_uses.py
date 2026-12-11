"""Record when each resource was last used, in a table retention does not reach.

Housekeeping suggests archiving what nobody has used for a while: agents,
skills, knowledge bases, MCP connections, channel bots, routines and watches.
Their use is recorded only in rows retention deletes (`agent_runs`,
`run_skill_uses`, `knowledge_searches`, `tool_calls`, `channel_sessions`,
`conversation_reads`, `suggestions`), so the latest use of each is copied into
`resource_last_uses` by a daily job (`app.services.usage`). A table of its own
rather than a column on each resource, because an update to a resource's row
moves its `updated_at`, which the console shows as "edited".

The backfill runs the job's statements once over the whole history, as they stand
in this revision. It only reads the source tables and adds no index to them, so on
a large database it can take a while. A resource with no recorded use gets a row
with no use and `tracked_since` set to now: "unused" is counted from the deploy,
never from before it. The watermark is set to now, so the first daily pass reads
from here less its margin.

Revision ID: 0433_resource_last_uses
Revises: 0432_routine_archive
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0433_resource_last_uses"
down_revision: str | None = "0432_routine_archive"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RESOURCE_TYPES = (
    "agent",
    "skill",
    "knowledge_base",
    "mcp_connection",
    "channel_bot",
    "routine",
    "watch",
)
_RESOURCE_TABLES = {
    "agent": "agents",
    "skill": "skills",
    "knowledge_base": "knowledge_bases",
    "mcp_connection": "mcp_connections",
    "channel_bot": "channel_bots",
    "routine": "agent_triggers",
    "watch": "watches",
}

_INSERT = (
    "INSERT INTO resource_last_uses "
    "(organization_id, resource_type, resource_id, last_used_at, last_used_by_user_id) "
)
# History written with foreign keys switched off (a restored dump, a replica load)
# can name an organization, a resource or a person that no longer exists; the copy
# keeps a use only while its organization and resource exist, without the person.
_WITH_LIVE_REFERENCES = """
SELECT latest.organization_id, latest.resource_type, latest.resource_id, latest.last_used_at,
       (SELECT u.id FROM users u WHERE u.id = latest.last_used_by_user_id)
FROM ({statement}) AS latest(
    organization_id, resource_type, resource_id, last_used_at, last_used_by_user_id
)
JOIN organizations o ON o.id = latest.organization_id
JOIN {table} resource ON resource.id = latest.resource_id
"""
_UPSERT = """
ON CONFLICT (organization_id, resource_type, resource_id) DO UPDATE
SET last_used_at = EXCLUDED.last_used_at, last_used_by_user_id = EXCLUDED.last_used_by_user_id
WHERE resource_last_uses.last_used_at IS NULL
   OR resource_last_uses.last_used_at < EXCLUDED.last_used_at
"""

_LATEST_USES = {
    "agent": """
        SELECT DISTINCT ON (r.organization_id, r.agent_id)
            r.organization_id, 'agent', r.agent_id, r.started_at, r.user_id
        FROM agent_runs r
        WHERE r.agent_id IS NOT NULL AND r.is_test = false AND r.improvement_run_id IS NULL AND r.surface NOT IN ('eval', 'follow_ups', 'proactive')
          AND r.started_at >= :since AND r.started_at < :until
          AND (CAST(:org AS uuid) IS NULL OR r.organization_id = CAST(:org AS uuid))
        ORDER BY r.organization_id, r.agent_id, r.started_at DESC
    """,
    "skill": """
        SELECT DISTINCT ON (u.organization_id, u.skill_id)
            u.organization_id, 'skill', u.skill_id,
            GREATEST(u.created_at, COALESCE(r.ended_at, u.created_at)), r.user_id
        FROM run_skill_uses u JOIN agent_runs r ON r.id = u.run_id
        WHERE (u.loaded OR u.resource_reads > 0) AND r.is_test = false AND r.improvement_run_id IS NULL AND r.surface NOT IN ('eval', 'follow_ups', 'proactive')
          AND GREATEST(u.created_at, COALESCE(r.ended_at, u.created_at)) >= :since
          AND GREATEST(u.created_at, COALESCE(r.ended_at, u.created_at)) < :until
          AND (CAST(:org AS uuid) IS NULL OR u.organization_id = CAST(:org AS uuid))
        ORDER BY u.organization_id, u.skill_id,
            GREATEST(u.created_at, COALESCE(r.ended_at, u.created_at)) DESC
    """,
    "knowledge_base": """
        SELECT DISTINCT ON (s.organization_id, base.id)
            s.organization_id, 'knowledge_base', base.id, s.created_at, r.user_id
        FROM knowledge_searches s
        JOIN agent_runs r ON r.id = s.run_id
        CROSS JOIN LATERAL unnest(s.knowledge_base_ids) AS base(id)
        WHERE r.is_test = false AND r.improvement_run_id IS NULL AND r.surface NOT IN ('eval', 'follow_ups', 'proactive')
          AND s.created_at >= :since AND s.created_at < :until
          AND (CAST(:org AS uuid) IS NULL OR s.organization_id = CAST(:org AS uuid))
        ORDER BY s.organization_id, base.id, s.created_at DESC
    """,
    "mcp_connection": """
        SELECT DISTINCT ON (c.organization_id, t.mcp_connection_id)
            c.organization_id, 'mcp_connection', t.mcp_connection_id, t.started_at,
            r.user_id
        FROM tool_calls t
        JOIN messages m ON m.id = t.message_id
        JOIN conversations c ON c.id = m.conversation_id
        JOIN agent_runs r ON r.id = m.run_id
        WHERE t.mcp_connection_id IS NOT NULL AND c.organization_id IS NOT NULL
          AND r.is_test = false AND r.improvement_run_id IS NULL AND r.surface NOT IN ('eval', 'follow_ups', 'proactive')
          AND t.started_at >= :since AND t.started_at < :until
          AND (CAST(:org AS uuid) IS NULL OR c.organization_id = CAST(:org AS uuid))
        ORDER BY c.organization_id, t.mcp_connection_id, t.started_at DESC
    """,
    "channel_bot": """
        SELECT DISTINCT ON (b.organization_id, b.id)
            b.organization_id, 'channel_bot', b.id, s.last_message_at, CAST(NULL AS uuid)
        FROM channel_sessions s JOIN channel_bots b ON b.id = s.bot_id
        WHERE s.last_message_at >= :since AND s.last_message_at < :until
          AND (CAST(:org AS uuid) IS NULL OR b.organization_id = CAST(:org AS uuid))
        ORDER BY b.organization_id, b.id, s.last_message_at DESC
    """,
    # A routine's output is read when somebody opens a conversation holding it: the
    # run's own messages there (its run log, a per-run chat) or an answer delivered
    # into one of the creator's chats - read after it arrived.
    "routine": """
        SELECT DISTINCT ON (output.organization_id, output.routine_id)
            output.organization_id, 'routine', output.routine_id, output.read_at, output.reader
        FROM (
            SELECT r.organization_id, r.routine_origin_id AS routine_id,
                   cr.read_at, cr.user_id AS reader
            FROM conversation_reads cr
            JOIN messages m ON m.conversation_id = cr.conversation_id
                AND m.run_id IS NOT NULL AND m.created_at <= cr.read_at
            JOIN agent_runs r ON r.id = m.run_id
                AND r.routine_kind = 'trigger' AND r.routine_origin_id IS NOT NULL
            WHERE cr.read_at >= :since AND cr.read_at < :until
            UNION ALL
            SELECT d.organization_id, d.trigger_id, cr.read_at, cr.user_id
            FROM conversation_reads cr
            JOIN routine_deliveries d ON d.conversation_id = cr.conversation_id
                AND d.status = 'delivered'
                AND COALESCE(d.updated_at, d.created_at) <= cr.read_at
            WHERE cr.read_at >= :since AND cr.read_at < :until
        ) AS output
        WHERE CAST(:org AS uuid) IS NULL OR output.organization_id = CAST(:org AS uuid)
        ORDER BY output.organization_id, output.routine_id, output.read_at DESC
    """,
    # A watch reports in its runs' conversations and as findings in its person's
    # Inbox: opening the one or deciding a finding is reading it.
    "watch": """
        SELECT DISTINCT ON (output.organization_id, output.watch_id)
            output.organization_id, 'watch', output.watch_id, output.read_at, output.reader
        FROM (
            SELECT r.organization_id, r.routine_origin_id AS watch_id,
                   cr.read_at, cr.user_id AS reader
            FROM conversation_reads cr
            JOIN messages m ON m.conversation_id = cr.conversation_id
                AND m.run_id IS NOT NULL AND m.created_at <= cr.read_at
            JOIN agent_runs r ON r.id = m.run_id
                AND r.routine_kind = 'watch' AND r.routine_origin_id IS NOT NULL
            WHERE cr.read_at >= :since AND cr.read_at < :until
            UNION ALL
            SELECT s.organization_id, s.watch_id, s.decided_at, s.user_id
            FROM suggestions s
            WHERE s.watch_id IS NOT NULL AND s.status IN ('accepted', 'dismissed')
              AND s.decided_at >= :since AND s.decided_at < :until
        ) AS output
        WHERE CAST(:org AS uuid) IS NULL OR output.organization_id = CAST(:org AS uuid)
        ORDER BY output.organization_id, output.watch_id, output.read_at DESC
    """,
}


def upgrade() -> None:
    op.create_table(
        "resource_last_uses",
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "tracked_since",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "resource_type IN (" + ", ".join(f"'{kind}'" for kind in _RESOURCE_TYPES) + ")",
            name="ck_resource_last_use_type",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("resource_last_uses_organization_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["last_used_by_user_id"],
            ["users.id"],
            name=op.f("resource_last_uses_last_used_by_user_id_fkey"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint(
            "organization_id", "resource_type", "resource_id", name=op.f("resource_last_uses_pkey")
        ),
    )
    op.create_index(
        "ix_resource_last_uses_recency",
        "resource_last_uses",
        ["organization_id", "resource_type", "last_used_at"],
    )
    op.create_index(
        op.f("resource_last_uses_last_used_by_user_id_idx"),
        "resource_last_uses",
        ["last_used_by_user_id"],
    )
    op.create_table(
        "usage_aggregations",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("aggregated_through", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("usage_aggregations_pkey")),
    )

    now = datetime.now(UTC)
    bind = op.get_bind()
    for resource_type, statement in _LATEST_USES.items():
        live = _WITH_LIVE_REFERENCES.format(
            statement=statement, table=_RESOURCE_TABLES[resource_type]
        )
        bind.execute(
            sa.text(_INSERT + live + _UPSERT),
            {"since": datetime(1970, 1, 1, tzinfo=UTC), "until": now, "org": None},
        )
    for resource_type, table in _RESOURCE_TABLES.items():
        bind.execute(
            sa.text(
                "INSERT INTO resource_last_uses (organization_id, resource_type, resource_id, "
                "tracked_since) "
                f"SELECT organization_id, '{resource_type}', id, :now FROM {table} "
                f"WHERE EXISTS (SELECT 1 FROM organizations o WHERE o.id = {table}.organization_id) "
                "ON CONFLICT (organization_id, resource_type, resource_id) DO NOTHING"
            ),
            {"now": now},
        )
    bind.execute(
        sa.text(
            "INSERT INTO usage_aggregations (name, aggregated_through) "
            "VALUES ('resource_last_uses', :now), ('resource_last_uses_tracking_started', :now)"
        ),
        {"now": now},
    )


def downgrade() -> None:
    op.drop_table("usage_aggregations")
    op.drop_index(
        op.f("resource_last_uses_last_used_by_user_id_idx"), table_name="resource_last_uses"
    )
    op.drop_index("ix_resource_last_uses_recency", table_name="resource_last_uses")
    op.drop_table("resource_last_uses")
