"""An organization's tool rules, and the standing consents to them."""

from typing import Any, NamedTuple, TypedDict
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, cast, func, literal, or_, select
from sqlalchemy import delete as sql_delete
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.mcp_connection import McpConnection
from app.db.models.organization_tool_rule import OrganizationToolRule, ToolRuleConsent

MAX_SERVERS_LEFT = 50
"""How many addresses a rule keeps beside its first, the one it was written for if there was
one. The oldest go first."""


class RuleColumns(TypedDict):
    """The columns that say what a rule means, written together or not at all."""

    decision: str
    source: str
    tool: str | None
    capability_id: str | None
    connection_id: UUID | None
    servers: list[dict[str, Any]]
    catalog_key: str | None
    server_name: str | None
    conditions: list[dict[str, object]]
    every_time: bool


class SharedServer(NamedTuple):
    """What a shared connection says of its server now."""

    url: str
    tools: list[object] | None
    """The names of the server's tools, for a rule about all of them."""


class RuleWithServers(NamedTuple):
    """A rule, with its connection, or with every shared connection to its catalog service."""

    rule: OrganizationToolRule
    servers: list[SharedServer]


class ConsentWithServer(NamedTuple):
    """A standing consent, and the URL its connection has now, if it is still there."""

    consent: ToolRuleConsent
    server_url: str | None


async def get_for_update(
    db: AsyncSession, rule_id: UUID, *, organization_id: UUID
) -> OrganizationToolRule | None:
    """One of the organization's rules, locked; another organization's is not found."""
    return await db.scalar(
        select(OrganizationToolRule)
        .where(
            OrganizationToolRule.id == rule_id,
            OrganizationToolRule.organization_id == organization_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )


# Only the names: a server's whole list, with its schemas, can be very long, and every
# run reads this again and again.
_TOOL_NAMES = func.jsonb_path_query_array(
    McpConnection.last_tools, cast("$[*].name", JSONPATH), type_=JSONB
)


async def list_for_org(
    db: AsyncSession, organization_id: UUID, *, rule_id: UUID | None = None
) -> list[RuleWithServers]:
    """The organization's rules in the order they were written, or one of them.

    A member's own connection says nothing of where a service is: it could name any
    server, and stop the whole organization from using it.
    """
    result = await db.execute(
        select(
            OrganizationToolRule,
            McpConnection.url,
            case((OrganizationToolRule.tool.is_(None), _TOOL_NAMES)),
        )
        .outerjoin(
            McpConnection,
            and_(
                McpConnection.organization_id == OrganizationToolRule.organization_id,
                McpConnection.scope == "org",
                McpConnection.purpose == "mcp",
                or_(
                    McpConnection.id == OrganizationToolRule.connection_id,
                    McpConnection.catalog_key == OrganizationToolRule.catalog_key,
                ),
            ),
        )
        .where(
            OrganizationToolRule.organization_id == organization_id,
            *(() if rule_id is None else (OrganizationToolRule.id == rule_id,)),
        )
        .order_by(
            OrganizationToolRule.created_at,
            OrganizationToolRule.id,
            McpConnection.created_at,
            McpConnection.id,
        )
    )
    found: dict[UUID, RuleWithServers] = {}
    for rule, url, tools in result:
        servers = found.setdefault(rule.id, RuleWithServers(rule, [])).servers
        if url is not None:
            servers.append(SharedServer(url, tools))
    return [*found.values()]


async def shared_servers(
    db: AsyncSession, organization_id: UUID, columns: RuleColumns
) -> list[SharedServer]:
    """The servers `list_for_org` would find for a rule with these columns."""
    connection_id, catalog_key = columns["connection_id"], columns["catalog_key"]
    if connection_id is None and catalog_key is None:
        return []
    result = await db.execute(
        select(McpConnection.url, case((literal(columns["tool"] is None), _TOOL_NAMES)))
        .where(
            McpConnection.organization_id == organization_id,
            McpConnection.scope == "org",
            McpConnection.purpose == "mcp",
            McpConnection.id == connection_id
            if connection_id is not None
            else McpConnection.catalog_key == catalog_key,
        )
        .order_by(McpConnection.created_at, McpConnection.id)
    )
    return [SharedServer(url, tools) for url, tools in result if url is not None]


async def count_for_org(db: AsyncSession, organization_id: UUID) -> int:
    return (
        await db.scalar(
            select(func.count())
            .select_from(OrganizationToolRule)
            .where(OrganizationToolRule.organization_id == organization_id)
        )
        or 0
    )


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    created_by_user_id: UUID | None,
    columns: RuleColumns,
) -> OrganizationToolRule:
    rule = OrganizationToolRule(
        organization_id=organization_id, created_by_user_id=created_by_user_id, **columns
    )
    db.add(rule)
    await db.flush()
    await db.refresh(rule)
    return rule


async def replace(
    db: AsyncSession, rule: OrganizationToolRule, *, columns: RuleColumns
) -> OrganizationToolRule:
    for column, value in columns.items():
        setattr(rule, column, value)
    await db.flush()
    await db.refresh(rule)
    return rule


async def delete(db: AsyncSession, rule: OrganizationToolRule) -> None:
    await db.delete(rule)
    await db.flush()


async def leave_server(
    db: AsyncSession,
    *,
    organization_id: UUID,
    server: dict[str, Any],
    server_name: str,
    connection_id: UUID | None = None,
    catalog_key: str | None = None,
) -> None:
    """Keep the rules about a shared connection and its catalog service on a server it leaves.

    Before it is moved or deleted: afterwards nothing else says that it was there. An
    organization's own service leaves one too, with no connection.
    """
    named = or_(
        *(() if connection_id is None else (OrganizationToolRule.connection_id == connection_id,)),
        *(() if catalog_key is None else (OrganizationToolRule.catalog_key == catalog_key,)),
    )
    rules = await db.scalars(
        select(OrganizationToolRule)
        .where(OrganizationToolRule.organization_id == organization_id, named)
        .order_by(OrganizationToolRule.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    for rule in rules:
        # Which tools the server has matters only to a rule about all of them.
        left = server if rule.tool is None else server | {"tools": None}
        later = [kept for kept in rule.servers[1:] if kept != left] + [left]
        rule.servers = rule.servers[:1] + later[-MAX_SERVERS_LEFT:]
        # A rule about a service goes by the service's name, not one connection's.
        if rule.connection_id == connection_id:
            rule.server_name = server_name
    await db.flush()


async def end_consents(db: AsyncSession, rule: OrganizationToolRule) -> int:
    """End every standing consent to a rule, and say how many there were."""
    ended = await db.scalars(
        sql_delete(ToolRuleConsent)
        .where(ToolRuleConsent.rule_id == rule.id)
        .returning(ToolRuleConsent.id)
    )
    return len(ended.all())


async def lock_for_org(db: AsyncSession, organization_id: UUID) -> None:
    """Hold the organization's rules as they are until the transaction ends.

    For a consent being written against them: a change to a rule ends its consents, and
    one that lands in between would leave a consent to a rule nobody was shown.
    """
    await db.execute(
        select(OrganizationToolRule)
        .where(OrganizationToolRule.organization_id == organization_id)
        .order_by(OrganizationToolRule.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def routine_consents(db: AsyncSession, routine_id: UUID) -> list[ConsentWithServer]:
    """Every consent recorded for a routine, whether or not it holds now."""
    return await _consents(db, ToolRuleConsent.routine_id == routine_id)


async def workflow_consents(
    db: AsyncSession, workflow_version_id: UUID, *, organization_id: UUID
) -> list[ConsentWithServer]:
    """Every consent recorded for a published workflow version, whether or not it holds now."""
    return await _consents(
        db,
        ToolRuleConsent.workflow_version_id == workflow_version_id,
        ToolRuleConsent.organization_id == organization_id,
    )


async def consents_for_org(db: AsyncSession, organization_id: UUID) -> list[ConsentWithServer]:
    """Every consent recorded in the organization, whether or not it holds now."""
    return await _consents(db, ToolRuleConsent.organization_id == organization_id)


async def _consents(db: AsyncSession, *where: ColumnElement[bool]) -> list[ConsentWithServer]:
    result = await db.execute(
        select(ToolRuleConsent, McpConnection.url)
        .outerjoin(McpConnection, McpConnection.id == ToolRuleConsent.connection_id)
        .where(*where)
        .order_by(ToolRuleConsent.created_at, ToolRuleConsent.id)
    )
    return [ConsentWithServer(*row) for row in result.all()]


async def create_consent(
    db: AsyncSession,
    *,
    organization_id: UUID,
    rule_id: UUID,
    routine_id: UUID | None,
    workflow_version_id: UUID | None,
    intent_hash: str | None,
    tool: str,
    connection_id: UUID | None,
    server: dict[str, str] | None,
    consented_by_user_id: UUID | None,
) -> ToolRuleConsent:
    consent = ToolRuleConsent(
        organization_id=organization_id,
        rule_id=rule_id,
        routine_id=routine_id,
        workflow_version_id=workflow_version_id,
        intent_hash=intent_hash,
        tool=tool,
        connection_id=connection_id,
        server=server,
        consented_by_user_id=consented_by_user_id,
    )
    db.add(consent)
    await db.flush()
    await db.refresh(consent)
    return consent


async def delete_consent(db: AsyncSession, consent: ToolRuleConsent) -> None:
    await db.delete(consent)
    await db.flush()
