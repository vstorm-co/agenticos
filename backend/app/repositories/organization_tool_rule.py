"""An organization's tool rules, and the standing consents to them."""

from typing import NamedTuple, TypedDict
from uuid import UUID

from sqlalchemy import and_, case, cast, func, select, update
from sqlalchemy import delete as sql_delete
from sqlalchemy.dialects.postgresql import JSONB, JSONPATH
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.mcp_connection import McpConnection
from app.db.models.organization_tool_rule import OrganizationToolRule, ToolRuleConsent


class RuleColumns(TypedDict):
    """The columns that say what a rule means, written together or not at all."""

    decision: str
    source: str
    tool: str | None
    capability_id: str | None
    connection_id: UUID | None
    server_address: str | None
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


async def follow_server(
    db: AsyncSession,
    *,
    organization_id: UUID,
    connection_id: UUID,
    server_address: str,
    server_name: str,
) -> None:
    """Keep the rules about a connection on the server it leads to now.

    For a connection about to be deleted: afterwards the address on the rule is all
    that says which other connections it covers.
    """
    await db.execute(
        update(OrganizationToolRule)
        .where(
            OrganizationToolRule.organization_id == organization_id,
            OrganizationToolRule.connection_id == connection_id,
        )
        .values(server_address=server_address, server_name=server_name)
    )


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


async def routine_consents(db: AsyncSession, routine_id: UUID) -> list[ToolRuleConsent]:
    """Every consent recorded for a routine, whether or not it holds now."""
    result = await db.scalars(
        select(ToolRuleConsent)
        .where(ToolRuleConsent.routine_id == routine_id)
        .order_by(ToolRuleConsent.created_at, ToolRuleConsent.id)
    )
    return list(result)


async def create_routine_consent(
    db: AsyncSession,
    *,
    organization_id: UUID,
    rule_id: UUID,
    routine_id: UUID,
    intent_hash: str,
    tool: str,
    connection_id: UUID | None,
    consented_by_user_id: UUID | None,
) -> ToolRuleConsent:
    consent = ToolRuleConsent(
        organization_id=organization_id,
        rule_id=rule_id,
        routine_id=routine_id,
        intent_hash=intent_hash,
        tool=tool,
        connection_id=connection_id,
        consented_by_user_id=consented_by_user_id,
    )
    db.add(consent)
    await db.flush()
    await db.refresh(consent)
    return consent


async def delete_consent(db: AsyncSession, consent: ToolRuleConsent) -> None:
    await db.delete(consent)
    await db.flush()
