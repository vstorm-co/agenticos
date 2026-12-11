"""The rules about agents: one nobody uses any more, and one still bound to what was put away."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from pydantic import JsonValue

from app.repositories import housekeeping_repo
from app.services.housekeeping.rules import Candidate, RuleInput
from app.services.resource_usage import live_agents_binding_each, live_agents_binding_mcp_each
from app.services.usage import UsageService

SPEND_WINDOW = timedelta(days=30)


class AgentUnused:
    """A published agent with no real run for the agent threshold → suggest archiving it.

    The threshold counts from the last real run, and never from before the agent was
    first published: a draft nobody could run yet is not an unused agent.

    A real run is what the last-use copy counts: not a Builder test, an eval, a
    follow-up or the platform's own proactive checks; a run as somebody's delegate, a
    routine's and a watch's do count. The saving is what evaluating it cost in 30 days, mostly its
    scheduled eval suites, which its archive pauses; with none it has no amount.
    """

    key = "agent_unused"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.agent
        if not threshold.enabled:
            return []
        published = await housekeeping_repo.live_agents(
            rule_input.db, organization_id=rule_input.organization_id
        )
        cutoff = rule_input.now - timedelta(days=threshold.days)
        uses = await UsageService(rule_input.db).last_uses(
            rule_input.organization_id, "agent", list(published)
        )
        since = {
            agent_id: max(use.unused_since, published[agent_id]) for agent_id, use in uses.items()
        }
        unused = [agent_id for agent_id, unused_since in since.items() if unused_since <= cutoff]
        spent = await housekeeping_repo.evaluation_spend_since(
            rule_input.db,
            organization_id=rule_input.organization_id,
            agent_ids=unused,
            since=rule_input.now - SPEND_WINDOW,
        )
        return [
            Candidate(
                resource_type="agent",
                resource_id=agent_id,
                reason_key="no_real_run",
                params={
                    "since": since[agent_id].isoformat(),
                    "days": (rule_input.now - since[agent_id]).days,
                },
                estimated_monthly_usd=spent[agent_id].quantize(Decimal("0.000001"))
                if agent_id in spent
                else None,
            )
            for agent_id in unused
        ]


class AgentArchivedBindings:
    """A live agent whose draft or served version binds an archived resource → suggest removing it.

    An archived skill, knowledge base or MCP server stays bound until somebody edits
    the agent, and while it is bound it is never offered for deletion. `bindings`
    names each one, by type, id and name, in the order the Agents list shows them.
    """

    key = "agent_archived_bindings"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        if not rule_input.settings.agent.enabled:
            return []
        db, organization_id = rule_input.db, rule_input.organization_id
        archived = await housekeeping_repo.archived_bindable(db, organization_id=organization_id)
        if not archived:
            return []

        def ids(resource_type: str) -> list[UUID]:
            return [resource_id for kind, resource_id, _ in archived if kind == resource_type]

        binding = {
            "skill": await live_agents_binding_each(
                db, organization_id=organization_id, kind="skill", resource_ids=ids("skill")
            ),
            "knowledge_base": await live_agents_binding_each(
                db,
                organization_id=organization_id,
                kind="knowledge_base",
                resource_ids=ids("knowledge_base"),
            ),
            "mcp_connection": await live_agents_binding_mcp_each(
                db, organization_id=organization_id, connection_ids=ids("mcp_connection")
            ),
        }
        bound: dict[UUID, list[JsonValue]] = {}
        for resource_type, resource_id, name in archived:
            for agent_id in sorted(binding[resource_type].get(resource_id, ())):
                bound.setdefault(agent_id, []).append(
                    {"type": resource_type, "id": str(resource_id), "name": name}
                )
        return [
            Candidate(
                resource_type="agent",
                resource_id=agent_id,
                reason_key="archived_bindings",
                params={"count": len(bindings), "bindings": bindings},
            )
            for agent_id, bindings in bound.items()
        ]
