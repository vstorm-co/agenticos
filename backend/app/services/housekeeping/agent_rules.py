"""The rule for agents nobody uses any more."""

from datetime import timedelta
from decimal import Decimal

from app.repositories import housekeeping_repo
from app.services.housekeeping.rules import Candidate, RuleInput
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
