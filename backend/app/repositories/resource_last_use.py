"""Copying the latest use of each resource into `resource_last_uses`, and reading it back.

Every statement here reads the tables that record a use and writes only
`resource_last_uses`, `usage_aggregations` and the read days in
`housekeeping_read_days`: the source tables are hot and retention deletes from
them, so nothing is added to them.
"""

from collections.abc import Sequence
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, TextClause, delete, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import Agent
from app.db.models.agent_run import RunSurface
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.channel_bot import ChannelBot
from app.db.models.housekeeping import HousekeepingReadDay
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.mcp_connection import McpConnection
from app.db.models.resource_last_use import (
    LAST_USE_AGGREGATION,
    PERSONAL_MCP_TRACKING_STARTED,
    TRACKING_STARTED,
    ResourceLastUse,
    UsageAggregation,
)
from app.db.models.skill import Skill
from app.db.models.watch import Watch

type Resource = Agent | Skill | KnowledgeBase | McpConnection | ChannelBot | AgentTrigger | Watch

RESOURCE_TABLES: dict[str, type[Resource]] = {
    "agent": Agent,
    "skill": Skill,
    "knowledge_base": KnowledgeBase,
    "mcp_connection": McpConnection,
    "channel_bot": ChannelBot,
    "routine": AgentTrigger,
    "watch": Watch,
}

_NOT_A_USE = (RunSurface.EVAL.value, RunSurface.FOLLOW_UPS.value)

COUNTED_RUN = (
    "r.is_test = false AND r.improvement_run_id IS NULL AND r.surface NOT IN ("
    + ", ".join(f"'{surface}'" for surface in _NOT_A_USE)
    + f") AND (r.surface <> '{RunSurface.PROACTIVE.value}' OR r.routine_kind = 'watch')"
)
"""Whether run `r` is somebody using what it touched.

The one filter every resource type applies. A Builder test, an eval, an Improve
candidate and an isolated run are the platform exercising an agent, not a person
or a routine relying on it: every isolated run is started with `surface=eval`
(eval runs, Improve search and system-agent grading), so the surface excludes
them. Follow-up suggestions and proactive work are the platform's own initiative,
except a watch's run: somebody set the watch up, as they would a routine.
"""

_UPSERT = """
ON CONFLICT (organization_id, resource_type, resource_id) DO UPDATE
SET last_used_at = EXCLUDED.last_used_at, last_used_by_user_id = EXCLUDED.last_used_by_user_id
WHERE resource_last_uses.last_used_at IS NULL
   OR resource_last_uses.last_used_at < EXCLUDED.last_used_at
"""

_INSERT = (
    "INSERT INTO resource_last_uses "
    "(organization_id, resource_type, resource_id, last_used_at, last_used_by_user_id) "
)

_USES: dict[str, str] = {
    "knowledge_base": f"""
        SELECT s.organization_id, 'knowledge_base', base.id, s.created_at, r.user_id
        FROM knowledge_searches s
        JOIN agent_runs r ON r.id = s.run_id
        CROSS JOIN LATERAL unnest(s.knowledge_base_ids) AS base(id)
        WHERE {COUNTED_RUN}
          AND s.created_at >= :since AND s.created_at < :until
          AND (CAST(:org AS uuid) IS NULL OR s.organization_id = CAST(:org AS uuid))
    """,  # noqa: S608 - only the module constant `COUNTED_RUN`, never input
    # A routine's output is read when somebody opens a conversation holding it: the
    # run's own messages there (its run log, a per-run chat) or an answer delivered
    # into one of the creator's chats - read after it arrived.
    "routine": """
        SELECT output.organization_id, 'routine', output.routine_id, output.read_at, output.reader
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
    """,
    # A watch reports in its runs' conversations and as findings in its person's
    # Inbox: opening the one or deciding a finding is reading it.
    "watch": """
        SELECT output.organization_id, 'watch', output.watch_id, output.read_at, output.reader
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
    """,
}
"""Every use of the resources whose read days are recorded, each a row of
`(organization_id, resource_type, resource_id, used_at, user_id)`."""

_USE_COLUMNS = "(organization_id, resource_type, resource_id, used_at, user_id)"

_LATEST_OF_USES = """
    SELECT DISTINCT ON (u.organization_id, u.resource_id)
        u.organization_id, u.resource_type, u.resource_id, u.used_at, u.user_id
    FROM ({uses}) AS u{columns}
    ORDER BY u.organization_id, u.resource_id, u.used_at DESC
"""

_LATEST_USES: dict[str, str] = {
    "agent": f"""
        SELECT DISTINCT ON (r.organization_id, r.agent_id)
            r.organization_id, 'agent', r.agent_id, r.started_at, r.user_id
        FROM agent_runs r
        WHERE r.agent_id IS NOT NULL AND {COUNTED_RUN}
          AND r.started_at >= :since AND r.started_at < :until
          AND (CAST(:org AS uuid) IS NULL OR r.organization_id = CAST(:org AS uuid))
        ORDER BY r.organization_id, r.agent_id, r.started_at DESC
    """,  # noqa: S608 - only the module constant `COUNTED_RUN`, never input
    "skill": f"""
        SELECT DISTINCT ON (u.organization_id, u.skill_id)
            u.organization_id, 'skill', u.skill_id,
            GREATEST(u.created_at, COALESCE(r.ended_at, u.created_at)), r.user_id
        FROM run_skill_uses u JOIN agent_runs r ON r.id = u.run_id
        WHERE (u.loaded OR u.resource_reads > 0) AND {COUNTED_RUN}
          AND GREATEST(u.created_at, COALESCE(r.ended_at, u.created_at)) >= :since
          AND GREATEST(u.created_at, COALESCE(r.ended_at, u.created_at)) < :until
          AND (CAST(:org AS uuid) IS NULL OR u.organization_id = CAST(:org AS uuid))
        ORDER BY u.organization_id, u.skill_id,
            GREATEST(u.created_at, COALESCE(r.ended_at, u.created_at)) DESC
    """,  # noqa: S608 - only the module constant `COUNTED_RUN`, never input
    "mcp_connection": f"""
        SELECT DISTINCT ON (c.organization_id, t.mcp_connection_id)
            c.organization_id, 'mcp_connection', t.mcp_connection_id, t.started_at,
            r.user_id
        FROM tool_calls t
        JOIN messages m ON m.id = t.message_id
        JOIN conversations c ON c.id = m.conversation_id
        JOIN agent_runs r ON r.id = m.run_id
        WHERE t.mcp_connection_id IS NOT NULL AND c.organization_id IS NOT NULL
          AND {COUNTED_RUN}
          AND t.started_at >= :since AND t.started_at < :until
          AND (CAST(:org AS uuid) IS NULL OR c.organization_id = CAST(:org AS uuid))
        ORDER BY c.organization_id, t.mcp_connection_id, t.started_at DESC
    """,  # noqa: S608 - only the module constant `COUNTED_RUN`, never input
    "channel_bot": """
        SELECT DISTINCT ON (b.organization_id, b.id)
            b.organization_id, 'channel_bot', b.id, s.last_message_at, CAST(NULL AS uuid)
        FROM channel_sessions s JOIN channel_bots b ON b.id = s.bot_id
        WHERE s.last_message_at >= :since AND s.last_message_at < :until
          AND (CAST(:org AS uuid) IS NULL OR b.organization_id = CAST(:org AS uuid))
        ORDER BY b.organization_id, b.id, s.last_message_at DESC
    """,
    **{
        kind: _LATEST_OF_USES.format(uses=uses, columns=_USE_COLUMNS)
        for kind, uses in _USES.items()
    },
}


_LIVE_USE = """
SELECT latest.organization_id, latest.resource_type, latest.resource_id, latest.last_used_at,
       (SELECT u.id FROM users u WHERE u.id = latest.last_used_by_user_id)
FROM ({latest}) AS latest(
    organization_id, resource_type, resource_id, last_used_at, last_used_by_user_id
)
JOIN organizations o ON o.id = latest.organization_id
JOIN {resources} resource ON resource.id = latest.resource_id
"""
"""Keeps a use only while its organization and its resource exist, and its user only
while that person does: a row a source table still holds can outlive either."""


def _statement(resource_type: str) -> TextClause:
    live = _LIVE_USE.format(
        latest=_LATEST_USES[resource_type],
        resources=RESOURCE_TABLES[resource_type].__tablename__,
    )
    return text(_INSERT + live + _UPSERT)


_READ_DAYS = """
INSERT INTO housekeeping_read_days (resource_type, resource_id, day, organization_id)
SELECT DISTINCT u.resource_type, u.resource_id, CAST(timezone('UTC', u.used_at) AS date),
       u.organization_id
FROM ({uses}) AS u{columns}
JOIN organizations o ON o.id = u.organization_id
JOIN {resources} resource ON resource.id = u.resource_id
ON CONFLICT DO NOTHING
"""
"""Every UTC day with a use in the window, for a resource and organization that still
exist; a day already recorded is left as it is."""


def _read_days_statement(resource_type: str) -> TextClause:
    return text(
        _READ_DAYS.format(
            uses=_USES[resource_type],
            columns=_USE_COLUMNS,
            resources=RESOURCE_TABLES[resource_type].__tablename__,
        )
    )


async def aggregate(
    db: AsyncSession, *, since: datetime, until: datetime, organization_id: UUID | None = None
) -> dict[str, int]:
    """Copy each resource's latest use in `[since, until)` over an older one.

    Each day in the window on which a routine's or watch's output was read, or a
    knowledge base searched, is recorded too, not only the day of the latest use.
    A use older than what a row already holds changes nothing, and a day already
    recorded stays one row, so overlapping windows are harmless. `organization_id`
    narrows it to one tenant.

    Returns:
        How many rows each resource type inserted or moved forward.
    """
    window = {"since": since, "until": until, "org": organization_id}
    written: dict[str, int] = {}
    for resource_type in _LATEST_USES:
        result = await db.execute(_statement(resource_type), window)
        written[resource_type] = int(getattr(result, "rowcount", 0) or 0)
    for resource_type in _USES:
        await db.execute(_read_days_statement(resource_type), window)
    return written


async def prune_orphans(db: AsyncSession) -> int:
    """Remove the rows whose resource no longer exists. The table has no foreign key to it."""
    removed = 0
    for resource_type, model in RESOURCE_TABLES.items():
        gone = ~select(model.id).where(model.id == ResourceLastUse.resource_id).exists()
        result = await db.execute(
            delete(ResourceLastUse).where(ResourceLastUse.resource_type == resource_type, gone)
        )
        removed += int(getattr(result, "rowcount", 0) or 0)
    return removed


async def aggregated_through(db: AsyncSession) -> datetime | None:
    """Up to when every use has been copied: the last successful daily run."""
    return await db.scalar(
        select(UsageAggregation.aggregated_through).where(
            UsageAggregation.name == LAST_USE_AGGREGATION
        )
    )


async def tracking_started(db: AsyncSession, *, personal_mcp: bool = False) -> datetime | None:
    """When this deployment began recording uses, or calls on a person's own MCP
    connection; nothing older is known."""
    name = PERSONAL_MCP_TRACKING_STARTED if personal_mcp else TRACKING_STARTED
    return await db.scalar(
        select(UsageAggregation.aggregated_through).where(UsageAggregation.name == name)
    )


async def mark_aggregated(db: AsyncSession, *, through: datetime) -> None:
    statement = insert(UsageAggregation).values(
        name=LAST_USE_AGGREGATION, aggregated_through=through
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[UsageAggregation.name],
            set_={"aggregated_through": statement.excluded.aggregated_through},
        )
    )


def _belongs(model: type[Resource], organization_id: UUID) -> ColumnElement[bool]:
    # A person's own MCP connection belongs to no organization; its uses are kept
    # under the organization they were made in.
    if model is McpConnection:
        return (McpConnection.organization_id == organization_id) | (
            McpConnection.organization_id.is_(None)
        )
    return model.organization_id == organization_id


async def last_uses(
    db: AsyncSession, *, organization_id: UUID, resource_type: str, resource_ids: Sequence[UUID]
) -> list[tuple[UUID, datetime, bool, ResourceLastUse | None]]:
    """Each resource of this organization with its creation time, whether it belongs to
    no organization (a person's own MCP connection), and its row, if any."""
    model = RESOURCE_TABLES[resource_type]
    if not resource_ids:
        return []
    result = await db.execute(
        select(model.id, model.created_at, model.organization_id.is_(None), ResourceLastUse)
        .outerjoin(
            ResourceLastUse,
            (ResourceLastUse.resource_id == model.id)
            & (ResourceLastUse.resource_type == resource_type)
            & (ResourceLastUse.organization_id == organization_id),
        )
        .where(model.id.in_(list(resource_ids)), _belongs(model, organization_id))
    )
    return [(row[0], row[1], row[2], row[3]) for row in result.all()]


async def record_read_day(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_ids: Sequence[UUID],
    day: date,
) -> None:
    """Record `day` as a read day of each resource, once, for a use no source table keeps."""
    if not resource_ids:
        return
    await db.execute(
        insert(HousekeepingReadDay)
        .values(
            [
                {
                    "organization_id": organization_id,
                    "resource_type": resource_type,
                    "resource_id": resource_id,
                    "day": day,
                }
                for resource_id in sorted(set(resource_ids))
            ]
        )
        .on_conflict_do_nothing()
    )


async def touch(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_ids: Sequence[UUID],
    user_id: UUID | None,
    at: datetime,
) -> None:
    """Record a use no source table keeps, in one upsert that only moves forward."""
    if not resource_ids:
        return
    statement = insert(ResourceLastUse).values(
        [
            {
                "organization_id": organization_id,
                "resource_type": resource_type,
                "resource_id": resource_id,
                "last_used_at": at,
                "last_used_by_user_id": user_id,
            }
            for resource_id in sorted(set(resource_ids))
        ]
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[
                ResourceLastUse.organization_id,
                ResourceLastUse.resource_type,
                ResourceLastUse.resource_id,
            ],
            set_={
                "last_used_at": statement.excluded.last_used_at,
                "last_used_by_user_id": statement.excluded.last_used_by_user_id,
            },
            where=or_(
                ResourceLastUse.last_used_at.is_(None),
                ResourceLastUse.last_used_at < statement.excluded.last_used_at,
            ),
        )
    )
