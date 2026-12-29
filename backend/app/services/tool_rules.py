"""An organization's tool rules: who writes them, what they are checked against, who they reach.

`tool_rules:manage` writes them. A rule is checked against what the tools look like
now - a misspelled argument would otherwise be a rule that never narrows, or never
applies - and where nothing describes the tool, the rule is kept with a warning
rather than refused.

The audit log holds the whole rule before and after each change, conditions
included, because the question it answers is who loosened a rule and how.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any, NamedTuple
from uuid import UUID

from fastmcp.tools import Tool
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.capabilities import all_capabilities
from app.agents.spec import (
    AgentSpec,
    OrgMcpServerRef,
    PersonalMcpServerRef,
    PlatformMcpServerRef,
)
from app.agents.tool_rules import (
    CapabilityToolSelector,
    JsonSchema,
    McpToolSelector,
    PlatformToolSelector,
    RuleInForce,
    RuleServer,
    ToolSelector,
    ToolSource,
    argument_problems,
    arguments_unchecked,
    server_address,
    work_per_rule,
)
from app.core.audit import record_audit
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.field_errors import named_field_problems, refused_field
from app.core.permissions import AuthContext, Perm
from app.db.models.mcp_connection import McpConnection
from app.db.models.organization_tool_rule import OrganizationToolRule
from app.db.models.resource_grant import Visibility
from app.repositories import mcp_connection_repo, organization_tool_rule_repo
from app.repositories.organization_tool_rule import RuleColumns, RuleWithServers
from app.schemas.tool_rules import (
    AgentToolRuleList,
    AgentToolRuleRead,
    OrganizationToolRuleSpec,
    ToolRuleChange,
    ToolRuleList,
    ToolRuleRead,
    ToolRuleUpdate,
    ToolRuleWarning,
)
from app.services import mcp_catalog
from app.services.access import MCP_CONNECTION, accessible_ids
from app.services.agent_registry import AgentRegistryService, bound_capability_ids
from app.services.capability_contracts import ToolContract, tool_contracts
from app.services.mcp_catalog import CatalogEntry

MAX_RULES = 200
"""How many rules one organization may have. Every tool call is held against all of them."""


class BoundServers(NamedTuple):
    """The MCP servers that agents are bound to: shared connections, and catalog services."""

    connections: Mapping[UUID, McpConnection]
    services: Mapping[str, CatalogEntry]

    def source(self, ref: OrgMcpServerRef | PersonalMcpServerRef) -> ToolSource:
        """Where the tools of one binding come from, whoever's account a run uses."""
        if isinstance(ref, OrgMcpServerRef):
            connection = self.connections.get(ref.connection_id)
            url = connection.url if connection else None
            key = connection.catalog_key if connection else None
            named = frozenset({ref.connection_id})
        else:
            key, named = ref.catalog_key, frozenset()
            service = self.services.get(key)
            url = service.url if service else None
        addresses = frozenset({server_address(url)}) if url else frozenset()
        return ToolSource("mcp", connection_ids=named, addresses=addresses, catalog_key=key)


async def bound_servers(
    db: AsyncSession, organization_id: UUID, specs: Iterable[AgentSpec]
) -> BoundServers:
    """The servers that these agents are bound to, read together."""
    refs = [ref for spec in specs for ref in spec.mcp_servers]
    return BoundServers(
        await mcp_connection_repo.get_org_scoped_by_ids(
            db,
            connection_ids=[ref.connection_id for ref in refs if isinstance(ref, OrgMcpServerRef)],
            organization_id=organization_id,
        ),
        await mcp_catalog.entries_for(
            db,
            {ref.catalog_key for ref in refs if isinstance(ref, PersonalMcpServerRef)},
            organization_id=organization_id,
        ),
    )


async def rules_in_force(db: AsyncSession, organization_id: UUID) -> list[RuleInForce]:
    """The organization's rules, ready to be held against a call."""
    rows = await organization_tool_rule_repo.list_for_org(db, organization_id)
    services = await mcp_catalog.entries_for(
        db,
        {found.rule.catalog_key for found in rows if found.rule.catalog_key},
        organization_id=organization_id,
    )
    return [_in_force(found, services.get(found.rule.catalog_key or "")) for found in rows]


def _in_force(found: RuleWithServers, service: CatalogEntry | None) -> RuleInForce:
    return RuleInForce(
        stored_rule(found.rule),
        _servers(found, service),
        rule_id=found.rule.id,
        every_time=found.rule.every_time,
    )


async def nameable(
    db: AsyncSession, ctx: AuthContext, connections: Sequence[McpConnection]
) -> list[McpConnection]:
    """The shared connections that the caller may write a rule about."""
    everybody = Visibility.ORG.value
    restricted = [found for found in connections if found.visibility != everybody]
    allowed = await accessible_ids(
        db, ctx, restricted, Perm.MCP_MANAGE, resource_type=MCP_CONNECTION
    )
    return [found for found in connections if found.visibility == everybody or found.id in allowed]


def _servers(found: RuleWithServers, service: CatalogEntry | None) -> list[RuleServer]:
    """Every address the server of a rule has or had, and the tools it is known to have there.

    Many services have no address in the catalog, because each customer's is another, so
    a rule about one goes by the organization's shared connections to it. A host of the
    catalog is one service's own, so every tool there counts.
    """
    servers = _kept(found.rule)
    if service is not None and service.url:
        servers.append(RuleServer.at(service.url))
    servers.extend(RuleServer.at(now.url, now.tools or ()) for now in found.servers)
    return [
        RuleServer(address=server.address) if server.address.host in catalog_hosts() else server
        for server in servers
    ]


@cache
def catalog_hosts() -> frozenset[str]:
    """The hosts that are one service's own. An organization's template may share its host."""
    return frozenset(server_address(entry.url).host for entry in mcp_catalog.CATALOG if entry.url)


def _kept(rule: OrganizationToolRule) -> list[RuleServer]:
    return [RuleServer.model_validate(server) for server in rule.servers]


def stored_rule(row: OrganizationToolRule) -> OrganizationToolRuleSpec:
    """The rule a row keeps."""
    selector = {
        "source": row.source,
        "tool": row.tool,
        "capability_id": row.capability_id,
        "connection_id": row.connection_id,
        "catalog_key": row.catalog_key,
    }
    return OrganizationToolRuleSpec.model_validate(
        {
            "decision": row.decision,
            "tool": {name: value for name, value in selector.items() if value is not None},
            "when": row.conditions,
            "every_time": row.every_time,
        }
    )


@dataclass(frozen=True)
class _Server:
    """The MCP server a rule is about, as the row keeps it."""

    name: str
    servers: Sequence[RuleServer] = ()


@dataclass(frozen=True)
class _Target:
    """What is known now about the tool a rule names."""

    exists: bool | None
    """`None` when nobody knows which tools the source has."""

    parameters: JsonSchema | None = None
    provider_runs_it: bool = False


@cache
def platform_tools() -> Mapping[str, ToolContract]:
    """The platform's own tools, by name. Fixed for a process."""
    # Imported here: the platform's tools load the agent runtime, and the worker that only
    # reads documents imports this module.
    from app.services.platform_mcp import agent_platform_tool_catalog

    return {
        tool.name: ToolContract(tool.summary, Tool.from_function(tool.function).parameters)
        for tool in agent_platform_tool_catalog()
    }


async def _capability_target(selector: CapabilityToolSelector) -> _Target:
    definition = next(
        (found for found in all_capabilities() if found.id == selector.capability_id), None
    )
    if definition is None:
        return _Target(exists=False)
    provider = definition.provider_executed
    provider_runs_it = provider is not None and (
        selector.tool is None or selector.tool in provider.tools
    )
    if selector.tool is None:
        return _Target(exists=True, provider_runs_it=provider_runs_it)
    contract = (await tool_contracts()).get(definition.id, {}).get(selector.tool)
    return _Target(
        exists=selector.tool in definition.tool_ids,
        parameters=contract.parameters if contract else None,
        provider_runs_it=provider_runs_it,
    )


def _platform_target(selector: PlatformToolSelector) -> _Target:
    if selector.tool is None:
        return _Target(exists=True)
    contract = platform_tools().get(selector.tool)
    return _Target(
        exists=contract is not None, parameters=contract.parameters if contract else None
    )


def _mcp_target(selector: McpToolSelector, connection: McpConnection | None) -> _Target:
    if selector.tool is None:
        return _Target(exists=True)
    if connection is None or connection.last_tools is None:
        return _Target(exists=None)
    for tool in connection.last_tools:
        if tool.get("name") == selector.tool:
            return _Target(exists=True, parameters=tool.get("input_schema"))
    return _Target(exists=False)


async def _target(rule: OrganizationToolRuleSpec, connection: McpConnection | None) -> _Target:
    if isinstance(rule.tool, CapabilityToolSelector):
        return await _capability_target(rule.tool)
    if isinstance(rule.tool, McpToolSelector):
        return _mcp_target(rule.tool, connection)
    return _platform_target(rule.tool)


def _warnings(
    rule: OrganizationToolRuleSpec, target: _Target, *, server_removed: bool, limit: int
) -> list[ToolRuleWarning]:
    warnings: list[ToolRuleWarning] = []
    if server_removed:
        warnings.append("server_removed")
    elif target.exists is None:
        warnings.append("tool_unchecked")
    if target.exists is False:
        warnings.append("tool_unknown")
    elif argument_problems(rule.when, target.parameters, limit):
        warnings.append("argument_unknown")
    elif arguments_unchecked(rule.when, target.parameters, limit):
        warnings.append("arguments_unchecked")
    if target.provider_runs_it:
        warnings.append("runs_locally")
    return warnings


def _changed(rule: OrganizationToolRuleSpec, data: ToolRuleChange) -> OrganizationToolRuleSpec:
    """The rule with the change made to it, refused on the field that contradicts the rest."""
    decision = data.decision or rule.decision
    tool = data.tool or rule.tool
    when = rule.when if data.when is None else data.when
    every_time = data.every_time
    if every_time is None:
        every_time = rule.every_time and decision == "ask"
    if when and tool.tool is None:
        raise refused_field(
            f"tool.{tool.source}.tool" if data.when is None else "when",
            "Conditions are about one tool's arguments. Choose the tool, or remove them.",
        )
    if every_time and decision == "deny":
        raise refused_field("every_time", "A rule that refuses every call asks nobody.")
    return OrganizationToolRuleSpec(decision=decision, tool=tool, when=when, every_time=every_time)


def _same_server(tool: ToolSelector, other: ToolSelector) -> bool:
    return (
        isinstance(tool, McpToolSelector)
        and isinstance(other, McpToolSelector)
        and (tool.connection_id, tool.catalog_key) == (other.connection_id, other.catalog_key)
    )


def _kept_with(row: OrganizationToolRule, server: _Server) -> list[RuleServer]:
    """The addresses a rule keeps, with the tools that its server is known to have now."""
    now = {one.address: one for one in server.servers}
    return [now.get(one.address, one) for one in _kept(row)]


def _columns(rule: OrganizationToolRuleSpec, server: _Server | None) -> RuleColumns:
    selector = rule.tool
    return RuleColumns(
        decision=rule.decision,
        source=selector.source,
        tool=selector.tool,
        capability_id=(
            selector.capability_id if isinstance(selector, CapabilityToolSelector) else None
        ),
        connection_id=selector.connection_id if isinstance(selector, McpToolSelector) else None,
        catalog_key=selector.catalog_key if isinstance(selector, McpToolSelector) else None,
        servers=[one.model_dump(mode="json") for one in server.servers] if server else [],
        server_name=server.name if server else None,
        conditions=[condition.model_dump(mode="json") for condition in rule.when],
        every_time=rule.every_time,
    )


async def _read(
    found: RuleWithServers,
    connection: McpConnection | None,
    service: CatalogEntry | None,
    limit: int,
) -> ToolRuleRead:
    row = found.rule
    rule = stored_rule(row)
    kept = [server.address.host for server in _kept(row)]
    urls = [service.url if service else None, *(now.url for now in found.servers)]
    hosts = [*dict.fromkeys(server_address(url).host for url in urls if url)] or kept[-1:]
    return ToolRuleRead(
        **dict(rule),
        id=row.id,
        server_name=connection.name if connection else row.server_name,
        server_addresses=hosts,
        former_addresses=[host for host in dict.fromkeys(kept) if host not in hosts],
        warnings=_warnings(
            rule,
            await _target(rule, connection),
            server_removed=row.connection_id is not None and connection is None,
            limit=limit,
        ),
        created_by_user_id=row.created_by_user_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def _read_all(
    db: AsyncSession, organization_id: UUID, *, rule_id: UUID | None = None
) -> list[ToolRuleRead]:
    found = await organization_tool_rule_repo.list_for_org(db, organization_id, rule_id=rule_id)
    rows = [one.rule for one in found]
    connections = await mcp_connection_repo.get_org_scoped_by_ids(
        db,
        connection_ids=[row.connection_id for row in rows if row.connection_id is not None],
        organization_id=organization_id,
    )
    services = await mcp_catalog.entries_for(
        db, {row.catalog_key for row in rows if row.catalog_key}, organization_id=organization_id
    )
    limit = work_per_rule(len(found))
    return [
        await _read(
            one,
            connections.get(one.rule.connection_id) if one.rule.connection_id else None,
            services.get(one.rule.catalog_key or ""),
            limit,
        )
        for one in found
    ]


async def _check_arguments(
    rule: OrganizationToolRuleSpec,
    connection: McpConnection | None,
    *,
    conditions_sent: bool = True,
) -> None:
    target = await _target(rule, connection)
    problems = argument_problems(rule.when, target.parameters)
    if problems and not conditions_sent:
        raise refused_field(
            f"tool.{rule.tool.source}.tool",
            "The rule's conditions do not fit this tool. Change them too, or remove them.",
        )
    if problems:
        raise BadRequestError(
            message="The rule names arguments that it cannot compare.",
            details={"fields": named_field_problems(problems, root="")},
        )


class ToolRuleService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list(self, ctx: AuthContext) -> ToolRuleList:
        """The organization's rules, each with what could not be checked about it."""
        items = await _read_all(self.db, ctx.organization_id)
        return ToolRuleList(items=items, total=len(items))

    async def create(self, ctx: AuthContext, rule: OrganizationToolRuleSpec) -> ToolRuleRead:
        """Write a rule for every agent of the organization.

        Raises:
            BadRequestError: The rule names no tool of this organization, or an argument
                its tool does not take - named on the field - or there are too many rules.
        """
        held = await organization_tool_rule_repo.count_for_org(self.db, ctx.organization_id)
        if held >= MAX_RULES:
            raise BadRequestError(
                message=f"An organization can have at most {MAX_RULES} tool rules.",
                details={"limit": MAX_RULES},
            )
        row = await organization_tool_rule_repo.create(
            self.db,
            organization_id=ctx.organization_id,
            created_by_user_id=ctx.subject_id,
            columns=await self._checked(ctx, rule),
        )
        await self._audit(
            ctx,
            row.id,
            "tool_rule.created",
            {"rule": rule.model_dump(mode="json"), "server_name": row.server_name},
        )
        [created] = await _read_all(self.db, ctx.organization_id, rule_id=row.id)
        return created

    async def update(self, ctx: AuthContext, rule_id: UUID, data: ToolRuleUpdate) -> ToolRuleRead:
        """Change a rule, and end the standing consents to it.

        What the change leaves alone is not checked again, so a rule about a deleted
        connection can still be tightened. With `keep`, consents end even where the rule
        stays as it is: the caller gives those that go on.
        """
        row = await self._get(ctx, rule_id)
        before, named = stored_rule(row), row.server_name
        rule = _changed(before, data)
        if rule == before and data.keep is None:
            [unchanged] = await _read_all(self.db, ctx.organization_id, rule_id=row.id)
            return unchanged
        row = await organization_tool_rule_repo.replace(
            self.db, row, columns=await self._checked_change(ctx, row, rule, data)
        )
        ended = await organization_tool_rule_repo.end_consents(self.db, row)
        await self._audit(
            ctx,
            row.id,
            "tool_rule.updated",
            {
                "rule_before": before.model_dump(mode="json"),
                "rule_after": rule.model_dump(mode="json"),
                "server_name_before": named,
                "server_name_after": row.server_name,
                "consents_ended": ended,
            },
        )
        [changed] = await _read_all(self.db, ctx.organization_id, rule_id=row.id)
        return changed

    async def delete(self, ctx: AuthContext, rule_id: UUID) -> None:
        """Lift a rule. The standing consents to it go with it."""
        row = await self._get(ctx, rule_id)
        details = {"rule": stored_rule(row).model_dump(mode="json"), "server_name": row.server_name}
        await organization_tool_rule_repo.delete(self.db, row)
        await self._audit(ctx, rule_id, "tool_rule.deleted", details)

    async def for_agent(self, ctx: AuthContext, agent_id: UUID) -> AgentToolRuleList:
        """Which tools of an agent's draft the organization's rules cover, and how.

        For whoever may read the agent's configuration, so it says that a rule depends
        on the arguments and not on which ones: the patterns are the organization's.
        """
        agent = await AgentRegistryService(self.db).get(ctx, agent_id)
        sources = await self._sources(ctx, AgentSpec.model_validate(agent.draft_spec))
        covered = [
            AgentToolRuleRead(
                source=source.kind,
                capability_id=source.capability_id,
                connection_id=next(iter(source.connection_ids), None),
                catalog_key=source.catalog_key,
                tool=tool,
                decision=covering.rule.decision,
                conditional=bool(covering.rule.when),
            )
            for covering in await rules_in_force(self.db, ctx.organization_id)
            for source in sources
            for tool in sorted(covering.tools_at(source), key=str)
        ]
        items = [*dict.fromkeys(covered)]
        return AgentToolRuleList(items=items, total=len(items))

    async def _sources(self, ctx: AuthContext, spec: AgentSpec) -> Sequence[ToolSource]:
        """Where an agent's tools come from, its inline specialists' included."""
        servers = await bound_servers(self.db, ctx.organization_id, [spec])
        return [
            *(
                ToolSource("capability", capability_id=capability_id)
                for capability_id in bound_capability_ids(spec)
            ),
            *(
                ToolSource("platform")
                if isinstance(ref, PlatformMcpServerRef)
                else servers.source(ref)
                for ref in spec.mcp_servers
            ),
        ]

    async def created(self, ctx: AuthContext, rule: OrganizationToolRuleSpec) -> RuleInForce:
        """A rule as it would be in force once written, after the same checks."""
        return await self._unsaved(ctx, None, await self._checked(ctx, rule))

    async def changed(
        self, ctx: AuthContext, rule_id: UUID, data: ToolRuleChange
    ) -> tuple[RuleInForce, bool]:
        """A rule as it would be in force after a change, and whether that changes it."""
        row = await self._get(ctx, rule_id)
        before = stored_rule(row)
        rule = _changed(before, data)
        columns = await self._checked_change(ctx, row, rule, data)
        return await self._unsaved(ctx, row.id, columns), rule != before

    async def _unsaved(
        self, ctx: AuthContext, rule_id: UUID | None, columns: RuleColumns
    ) -> RuleInForce:
        row = OrganizationToolRule(id=rule_id, organization_id=ctx.organization_id, **columns)
        servers = await organization_tool_rule_repo.shared_servers(
            self.db, ctx.organization_id, columns
        )
        key = columns["catalog_key"]
        service = (
            None
            if key is None
            else await mcp_catalog.entry_for(self.db, key, organization_id=ctx.organization_id)
        )
        return _in_force(RuleWithServers(row, servers), service)

    async def _checked(self, ctx: AuthContext, rule: OrganizationToolRuleSpec) -> RuleColumns:
        connection = await self._connection(ctx, rule)
        server = await self._checked_server(ctx, rule, connection)
        await _check_arguments(rule, connection)
        return _columns(rule, server)

    async def _checked_change(
        self,
        ctx: AuthContext,
        row: OrganizationToolRule,
        rule: OrganizationToolRuleSpec,
        data: ToolRuleChange,
    ) -> RuleColumns:
        before = stored_rule(row)
        connection = await self._connection(ctx, rule)
        server = None if row.server_name is None else _Server(row.server_name, _kept(row))
        if rule.tool != before.tool:
            server = await self._checked_server(ctx, rule, connection)
            if server is not None and _same_server(rule.tool, before.tool):
                server = _Server(server.name, _kept_with(row, server))
        if (rule.tool, rule.when) != (before.tool, before.when):
            await _check_arguments(rule, connection, conditions_sent=data.when is not None)
        return _columns(rule, server)

    async def _get(self, ctx: AuthContext, rule_id: UUID) -> OrganizationToolRule:
        """One of this organization's rules, locked for a change."""
        row = await organization_tool_rule_repo.get_for_update(
            self.db, rule_id, organization_id=ctx.organization_id
        )
        if row is None:
            raise NotFoundError(message="Tool rule not found", details={"rule_id": rule_id})
        return row

    async def _connection(
        self, ctx: AuthContext, rule: OrganizationToolRuleSpec
    ) -> McpConnection | None:
        """The connection a rule names, unless it is gone or another organization's."""
        if not isinstance(rule.tool, McpToolSelector) or rule.tool.connection_id is None:
            return None
        return await mcp_connection_repo.get_org_scoped_by_id(
            self.db, connection_id=rule.tool.connection_id, organization_id=ctx.organization_id
        )

    async def _checked_server(
        self, ctx: AuthContext, rule: OrganizationToolRuleSpec, connection: McpConnection | None
    ) -> _Server | None:
        """The MCP server a rule names, after refusing a rule that names nothing here.

        A tool missing from the connection's `last_tools` is not refused. That is the last
        list one connection got, and the rule also covers other connections to the server,
        which may have other tools. The answer to the save says `tool_unknown`.
        """
        selector = rule.tool
        if isinstance(selector, McpToolSelector):
            if selector.catalog_key is not None:
                entry = await mcp_catalog.entry_for(
                    self.db, selector.catalog_key, organization_id=ctx.organization_id
                )
                if entry is None:
                    raise refused_field(
                        "tool.mcp.catalog_key", "No service in the catalog has this key."
                    )
                return _Server(entry.name, [RuleServer.at(entry.url)] if entry.url else [])
            # A connection the caller cannot open is answered like one that does not
            # exist, so a guessed id tells nothing.
            if connection is None or not await nameable(self.db, ctx, [connection]):
                raise refused_field(
                    "tool.mcp.connection_id", "The organization has no such connection."
                )
            # Which tools the server has matters only to a rule about all of them.
            tools = connection.last_tools or () if selector.tool is None else ()
            names = [tool.get("name") for tool in tools]
            return _Server(connection.name, [RuleServer.at(connection.url, names)])
        target = await _target(rule, None)
        if not target.exists:
            if isinstance(selector, CapabilityToolSelector) and selector.capability_id not in {
                definition.id for definition in all_capabilities()
            }:
                raise refused_field(
                    "tool.capability.capability_id", "There is no capability with this id."
                )
            raise refused_field(f"tool.{selector.source}.tool", "There is no tool with this name.")
        return None

    async def _audit(
        self, ctx: AuthContext, rule_id: UUID, action: str, details: dict[str, Any]
    ) -> None:
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=ctx.organization_id,
            action=action,
            target_type="tool_rule",
            target_id=str(rule_id),
            details=details,
        )
