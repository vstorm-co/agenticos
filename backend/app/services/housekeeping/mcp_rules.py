"""The rules about MCP connections: an organization server no agent called, and a
member's own connection its owner stopped calling.

An account connection - a mailbox a routine or watch reads - is left alone. An
organization server belongs to the live agents that bind it, as a skill does: while
any of them is suggested, the server's suggestion waits.
"""

from datetime import timedelta

from app.repositories import housekeeping_repo, resource_last_use_repo
from app.services.housekeeping.personal_mcp import judged_here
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


class McpPersonalUnused:
    """Its owner called no tool on their own connection for the MCP threshold → suggest
    archiving it, to them alone.

    Calls count from when they began to be recorded against a personal connection,
    in whichever organization they were made; one organization judges each
    connection (`personal_mcp`). A connection an active routine or watch reads is
    never suggested, nor one whose service an agent binds to each person's own
    account and its owner ran within the threshold, as that agent may call it next.
    """

    key = "mcp_personal_unused"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.mcp_connection
        db = rule_input.db
        started = await resource_last_use_repo.tracking_started(db, personal_mcp=True)
        if not threshold.enabled or started is None:
            return []
        cutoff = rule_input.now - timedelta(days=threshold.days)
        idle = [
            (judged, since)
            for judged in await judged_here(
                db, organization_id=rule_input.organization_id, archived=False
            )
            if (since := judged.last_used_at or max(judged.connection.created_at, started))
            <= cutoff
        ]
        held = await housekeeping_repo.mcp_held_anywhere(
            db, connection_ids=[judged.connection.id for judged, _ in idle]
        )
        ran = await housekeeping_repo.ran_personal_bindings(
            db,
            wanted=[
                (judged.owner_id, key)
                for judged, _ in idle
                if (key := judged.connection.catalog_key) is not None
            ],
            since=cutoff,
        )
        return [
            Candidate(
                resource_type="mcp_connection",
                resource_id=judged.connection.id,
                reason_key="personal_not_called",
                params={
                    "since": since.isoformat(),
                    "days": (rule_input.now - since).days,
                    "last_called_at": None
                    if judged.last_used_at is None
                    else judged.last_used_at.isoformat(),
                    "server_key": judged.connection.catalog_key,
                },
                owner_user_id=judged.owner_id,
            )
            for judged, since in idle
            if judged.connection.id not in held
            and (judged.owner_id, judged.connection.catalog_key) not in ran
        ]


def checks_per_day(*, enabled: bool) -> int:
    """The most times a day the scheduled sweep can dial a server; none while it is off.

    A ceiling, not a count: each sweep takes a bounded batch of the deployment's
    servers, least recently checked first, so past one batch a server is reached
    on fewer sweeps than this.
    """
    return timedelta(days=1) // HEALTH_CHECK_EVERY if enabled else 0
