"""What a new tool rule can name: the tools of the capabilities, the MCP servers and the platform.

Only what is stored is read. No MCP server is asked for its tools, so a connection that was
never tested has none to show, and the number of queries is the same for any number of
connections.

The servers write the schemas of their tools, so what is read of them all has a limit.

A member's own connection is not in the list, and nothing says that there is one. A rule
reaches it through the server's catalog service.
"""

from collections.abc import Iterator

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import all_capabilities
from app.agents.tool_rules import (
    MAX_LISTING_WORK,
    JsonSchema,
    server_address,
    tool_arguments,
)
from app.core.permissions import AuthContext
from app.db.models.mcp_connection import McpConnection
from app.repositories import mcp_connection_repo
from app.schemas.tool_rules import RuleArgument, RuleTool, RuleToolSource, RuleToolSourceList
from app.services import mcp_catalog
from app.services.capability_contracts import ToolContract, tool_contracts
from app.services.mcp_catalog import CatalogEntry
from app.services.tool_rules import nameable, platform_tools

MAX_CONNECTIONS_WORK = 250_000
"""As :data:`MAX_LISTING_WORK`, for the tools of all connections together."""


class ToolRuleChoiceService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list(self, ctx: AuthContext) -> RuleToolSourceList:
        """Every tool that a rule of the organization can name."""
        connections, _ = await mcp_connection_repo.list_org_scoped(
            self.db, organization_id=ctx.organization_id
        )
        connections = await nameable(self.db, ctx, connections)
        tools = sum(len(connection.last_tools or ()) for connection in connections)
        limit = min(MAX_LISTING_WORK, MAX_CONNECTIONS_WORK // max(tools, 1))
        templates = await mcp_catalog.organization_entries(self.db, ctx.organization_id)
        items = [
            *_capabilities(await tool_contracts()),
            *(_connection(connection, limit) for connection in connections),
            *map(_service, (*templates, *mcp_catalog.CATALOG)),
            _platform(),
        ]
        return RuleToolSourceList(items=items, total=len(items))


def _capabilities(contracts: dict[str, dict[str, ToolContract]]) -> Iterator[RuleToolSource]:
    for definition in all_capabilities():
        described = contracts.get(definition.id, {})
        tools = [
            _tool(
                tool.id,
                tool.description,
                described[tool.id].parameters if tool.id in described else None,
            )
            for tool in definition.tools
        ]
        if tools:
            yield RuleToolSource(
                source="capability", capability_id=definition.id, name=definition.name, tools=tools
            )


def _connection(connection: McpConnection, limit: int) -> RuleToolSource:
    tools = connection.last_tools
    return RuleToolSource(
        source="mcp",
        connection_id=connection.id,
        catalog_key=connection.catalog_key,
        name=connection.name,
        server_address=server_address(connection.url).host,
        tools=None
        if tools is None
        else [
            _tool(tool["name"], tool.get("description") or "", tool.get("input_schema"), limit)
            for tool in tools
        ],
    )


def _service(entry: CatalogEntry) -> RuleToolSource:
    return RuleToolSource(
        source="mcp",
        catalog_key=entry.key,
        name=entry.name,
        server_address=server_address(entry.url).host if entry.url else None,
        tools=None,
    )


def _platform() -> RuleToolSource:
    return RuleToolSource(
        source="platform",
        tools=[
            _tool(name, contract.description, contract.parameters)
            for name, contract in platform_tools().items()
        ],
    )


def _tool(
    name: str,
    description: str,
    parameters: JsonSchema | None,
    limit: int = MAX_LISTING_WORK,
) -> RuleTool:
    arguments = tool_arguments(parameters, limit)
    return RuleTool(
        tool=name,
        description=next(iter(description.strip().splitlines()), ""),
        arguments=[
            RuleArgument(
                name=found.path,
                type=found.kind,
                values=None if found.values is None else list(found.values),
            )
            for found in arguments.listed
        ],
        arguments_incomplete=arguments.incomplete,
    )
