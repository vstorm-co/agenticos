"""An organization's tool rules, and the standing consents to them."""

from typing import Any, NamedTuple, TypedDict
from uuid import UUID

from sqlalchemy import and_, case, cast, func, select
from sqlalchemy import delete as sql_delete
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.mcp_connection import McpConnection
from app.db.models.organization_tool_rule import OrganizationToolRule, ToolRuleConsent

MAX_SERVERS_LEFT = 50
"""How many addresses a rule keeps beside the one it was written for. The oldest go first."""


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


class RuleWithServer(NamedTuple):
    """A rule, and what is known of its connection now. Nothing is, once that is gone."""

    rule: OrganizationToolRule
    server_url: str | None
    server_tools: list[object] | None
    """The names of the server's tools, for a rule about all of them."""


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


async def list_for_org(db: AsyncSession, organization_id: UUID) -> list[RuleWithServer]:
    """The organization's rules in the order they were written."""
    # Only the names: a server's whole list, with its schemas, can be very long, and
    # every run reads this again and again.
    names = func.jsonb_path_query_array(
        McpConnection.last_tools, cast("$[*].name", JSONPATH), type_=JSONB
    )
    result = await db.execute(
        select(
            OrganizationToolRule,
            McpConnection.url,
            case((OrganizationToolRule.tool.is_(None), names)),
        )
        .outerjoin(
            McpConnection,
            and_(
                McpConnection.id == OrganizationToolRule.connection_id,
                McpConnection.organization_id == OrganizationToolRule.organization_id,
            ),
        )
        .where(OrganizationToolRule.organization_id == organization_id)
        .order_by(OrganizationToolRule.created_at, OrganizationToolRule.id)
    )
    return [RuleWithServer(*row) for row in result.all()]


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
    """Keep the rules about a connection, or about a catalog service, on a server it leaves.

    Before it is moved or deleted: afterwards nothing else says that it was there.
    """
    named = (
        OrganizationToolRule.catalog_key == catalog_key
        if connection_id is None
        else OrganizationToolRule.connection_id == connection_id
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
    result = await db.execute(
        select(ToolRuleConsent, McpConnection.url)
        .outerjoin(McpConnection, McpConnection.id == ToolRuleConsent.connection_id)
        .where(ToolRuleConsent.routine_id == routine_id)
        .order_by(ToolRuleConsent.created_at, ToolRuleConsent.id)
    )
    return [ConsentWithServer(*row) for row in result.all()]


async def create_routine_consent(
    db: AsyncSession,
    *,
    organization_id: UUID,
    rule_id: UUID,
    routine_id: UUID,
    intent_hash: str,
    tool: str,
    connection_id: UUID | None,
    server: dict[str, str] | None,
    consented_by_user_id: UUID | None,
) -> ToolRuleConsent:
    consent = ToolRuleConsent(
        organization_id=organization_id,
        rule_id=rule_id,
        routine_id=routine_id,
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
