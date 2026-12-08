"""The rule about MCP connections: an organization server no agent called.

Only the organization's own MCP servers are judged. A member's personal
connection and an account connection - a mailbox a routine or watch reads - are
left alone. A connection belongs to the live agents that bind it, as a skill
does: while any of them is suggested, the connection's suggestion waits.
"""

from datetime import timedelta

from app.repositories import housekeeping_repo
from app.services.housekeeping.rules import Candidate, RuleInput, agents_run_since
from app.services.mcp_connection import HEALTH_CHECK_EVERY
from app.services.resource_usage import live_agents_binding_mcp_each
from app.services.usage import UsageService

OUTAGE_WINDOW = timedelta(days=30)
"""How far back outage alerts are counted, for what archiving would stop."""


class McpUnused:
    """No agent called a tool on the server for the MCP threshold → suggest archiving it.

    A call counts in a run the last-use copy counts. A connection an active
    routine or watch reads, or a published workflow calls, leaves no tool call
    behind and is never suggested, nor is one bound to an agent that ran within
    the threshold, as the agent may call it on its next run. There is no amount:
    what archiving stops is the scheduled health check and its outage alerts.
    """

    key = "mcp_unused"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.mcp_connection
        if not threshold.enabled:
            return []
        db, organization_id = rule_input.db, rule_input.organization_id
        servers = {
            server.id: server
            for server in await housekeeping_repo.live_mcp_servers(
                db, organization_id=organization_id
            )
        }
        cutoff = rule_input.now - timedelta(days=threshold.days)
        uses = await UsageService(db).last_uses(organization_id, "mcp_connection", sorted(servers))
        idle = [server_id for server_id, use in uses.items() if use.unused_since <= cutoff]
        held = await housekeeping_repo.mcp_holders(
            db, organization_id=organization_id, connection_ids=idle
        )
        idle = [server_id for server_id in idle if server_id not in held]
        binding = await live_agents_binding_mcp_each(
            db, organization_id=organization_id, connection_ids=idle
        )
        running = await agents_run_since(
            rule_input, {agent_id for agents in binding.values() for agent_id in agents}, cutoff
        )
        alerts = await housekeeping_repo.outage_alerts_since(
            db,
            organization_id=organization_id,
            connection_ids=idle,
            since=rule_input.now - OUTAGE_WINDOW,
        )
        found: list[Candidate] = []
        for server_id in idle:
            agents = binding.get(server_id, set())
            if agents & running:
                continue
            use, server = uses[server_id], servers[server_id]
            found.append(
                Candidate(
                    resource_type="mcp_connection",
                    resource_id=server_id,
                    reason_key="not_called",
                    params={
                        "since": use.unused_since.isoformat(),
                        "days": (rule_input.now - use.unused_since).days,
                        "last_called_at": None
                        if use.last_used_at is None
                        else use.last_used_at.isoformat(),
                        "agents": len(agents),
                        "checks_per_day": checks_per_day(enabled=server.is_enabled),
                        "outage_alerts": alerts.get(server_id, 0),
                        "server_key": server.catalog_key,
                    },
                    belongs_to=tuple(("agent", agent_id) for agent_id in sorted(agents)),
                )
            )
        return found


def checks_per_day(*, enabled: bool) -> int:
    """The most times a day the scheduled sweep can dial a server; none while it is off.

    A ceiling, not a count: each sweep takes a bounded batch of the deployment's
    servers, least recently checked first, so past one batch a server is reached
    on fewer sweeps than this.
    """
    return timedelta(days=1) // HEALTH_CHECK_EVERY if enabled else 0
