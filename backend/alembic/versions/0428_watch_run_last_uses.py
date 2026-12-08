"""Copy the uses made by watch runs that the last-use copy skipped.

A watch's check is a run on the proactive surface. The copy in
`resource_last_uses` used to skip every proactive run, so an agent, skill,
knowledge base or MCP connection used only by a watch looked unused. The daily
job counts a watch's runs from this revision on, but only from its watermark
less its margin; this backfill reads the watch runs before that. It moves a last
use only forward, so it is safe to run again, and the downgrade leaves the copy
as it is: an older last use is never more correct than this one.

Revision ID: 0428_watch_run_last_uses
Revises: 0427_housekeeping_knowledge
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0428_watch_run_last_uses"
down_revision: str | None = "0427_housekeeping_knowledge"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_WATCH_RUN = (
    "r.is_test = false AND r.improvement_run_id IS NULL "
    "AND r.surface = 'proactive' AND r.routine_kind = 'watch'"
)
_RESOURCE_TABLES = {
    "agent": "agents",
    "skill": "skills",
    "knowledge_base": "knowledge_bases",
    "mcp_connection": "mcp_connections",
}
_INSERT = (
    "INSERT INTO resource_last_uses "
    "(organization_id, resource_type, resource_id, last_used_at, last_used_by_user_id) "
)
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
    "agent": f"""
        SELECT DISTINCT ON (r.organization_id, r.agent_id)
            r.organization_id, 'agent', r.agent_id, r.started_at, r.user_id
        FROM agent_runs r
        WHERE r.agent_id IS NOT NULL AND {_WATCH_RUN}
        ORDER BY r.organization_id, r.agent_id, r.started_at DESC
    """,
    "skill": f"""
        SELECT DISTINCT ON (u.organization_id, u.skill_id)
            u.organization_id, 'skill', u.skill_id,
            GREATEST(u.created_at, COALESCE(r.ended_at, u.created_at)), r.user_id
        FROM run_skill_uses u JOIN agent_runs r ON r.id = u.run_id
        WHERE (u.loaded OR u.resource_reads > 0) AND {_WATCH_RUN}
        ORDER BY u.organization_id, u.skill_id,
            GREATEST(u.created_at, COALESCE(r.ended_at, u.created_at)) DESC
    """,
    "knowledge_base": f"""
        SELECT DISTINCT ON (s.organization_id, base.id)
            s.organization_id, 'knowledge_base', base.id, s.created_at, r.user_id
        FROM knowledge_searches s
        JOIN agent_runs r ON r.id = s.run_id
        CROSS JOIN LATERAL unnest(s.knowledge_base_ids) AS base(id)
        WHERE {_WATCH_RUN}
        ORDER BY s.organization_id, base.id, s.created_at DESC
    """,
    "mcp_connection": f"""
        SELECT DISTINCT ON (c.organization_id, t.mcp_connection_id)
            c.organization_id, 'mcp_connection', t.mcp_connection_id, t.started_at,
            r.user_id
        FROM tool_calls t
        JOIN messages m ON m.id = t.message_id
        JOIN conversations c ON c.id = m.conversation_id
        JOIN agent_runs r ON r.id = m.run_id
        WHERE t.mcp_connection_id IS NOT NULL AND c.organization_id IS NOT NULL
          AND {_WATCH_RUN}
        ORDER BY c.organization_id, t.mcp_connection_id, t.started_at DESC
    """,
}


def upgrade() -> None:
    bind = op.get_bind()
    for resource_type, statement in _LATEST_USES.items():
        live = _WITH_LIVE_REFERENCES.format(
            statement=statement, table=_RESOURCE_TABLES[resource_type]
        )
        bind.execute(sa.text(_INSERT + live + _UPSERT))


def downgrade() -> None:
    pass
