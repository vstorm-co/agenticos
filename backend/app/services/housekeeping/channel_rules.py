"""The rule about channel bots: a bot nobody has messaged.

A bot belongs to the live agent it answers as. While that agent is itself
suggested, the bot's suggestion waits: archiving the agent switches its channel
exposure off, and the bot is judged on its own after that.
"""

from datetime import timedelta

from app.repositories import housekeeping_repo
from app.services.housekeeping.rules import Candidate, RuleInput
from app.services.usage import UsageService


class BotUnused:
    """No message reached a switched-on bot for the channel threshold → suggest deactivating it.

    A message in any of the bot's chats counts. A bot never messaged is idle from
    when it was created or tracking started, whichever is later. There is no
    amount: a bot costs nothing until somebody writes to it.
    """

    key = "bot_unused"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.channel_bot
        if not threshold.enabled:
            return []
        db, organization_id = rule_input.db, rule_input.organization_id
        bots = [
            bot.id for bot in await housekeeping_repo.live_bots(db, organization_id=organization_id)
        ]
        cutoff = rule_input.now - timedelta(days=threshold.days)
        uses = await UsageService(db).last_uses(organization_id, "channel_bot", sorted(bots))
        idle = [bot_id for bot_id, use in uses.items() if use.unused_since <= cutoff]
        agents = await housekeeping_repo.bound_agents(
            db, organization_id=organization_id, bot_ids=idle
        )
        found: list[Candidate] = []
        for bot_id in idle:
            use, agent = uses[bot_id], agents.get(bot_id)
            found.append(
                Candidate(
                    resource_type="channel_bot",
                    resource_id=bot_id,
                    reason_key="no_message",
                    params={
                        "since": use.unused_since.isoformat(),
                        "days": (rule_input.now - use.unused_since).days,
                        "last_message_at": None
                        if use.last_used_at is None
                        else use.last_used_at.isoformat(),
                        "agents": 0 if agent is None else 1,
                    },
                    belongs_to=() if agent is None else (("agent", agent.id),),
                )
            )
        return found
