"""The rules about skills: a skill no run loads, and a fork nobody reads.

A skill belongs to the live agents that bind it: while any of them is suggested
for review, the skill's suggestion waits, because archiving the agent is what to
decide first. A skill bound to an agent that ran within the threshold is never
suggested, as the agent may load it on its next run. A fork belongs to its skill.
"""

from datetime import timedelta

from app.db.models.skill import Skill
from app.repositories import housekeeping_repo, skill_version_repo
from app.services.housekeeping.rules import Candidate, RuleInput
from app.services.resource_usage import live_agents_binding_each
from app.services.skill_agents import SkillAgentService
from app.services.skill_versions import ARCHIVE_AFTER
from app.services.usage import UsageService


class SkillUnused:
    """No run loaded the skill for the skill threshold → suggest archiving it.

    A load is a run that read the skill's body or one of its files, in a run the
    last-use copy counts. The threshold counts from the last load, or for a skill
    never loaded, from its creation or the day uses began to be recorded.
    """

    key = "skill_unused"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.skill
        if not threshold.enabled:
            return []
        usage = UsageService(rule_input.db)
        skills = await housekeeping_repo.live_skills(
            rule_input.db, organization_id=rule_input.organization_id
        )
        cutoff = rule_input.now - timedelta(days=threshold.days)
        uses = await usage.last_uses(rule_input.organization_id, "skill", skills)
        unused = [skill_id for skill_id, use in uses.items() if use.unused_since <= cutoff]
        binding = await live_agents_binding_each(
            rule_input.db,
            organization_id=rule_input.organization_id,
            kind="skill",
            resource_ids=unused,
        )
        agent_uses = await usage.last_uses(
            rule_input.organization_id,
            "agent",
            sorted({agent_id for agents in binding.values() for agent_id in agents}),
        )
        running = {
            agent_id
            for agent_id, use in agent_uses.items()
            if use.last_used_at is not None and use.last_used_at > cutoff
        }
        found: list[Candidate] = []
        for skill_id in unused:
            agents = binding.get(skill_id, set())
            if agents & running:
                continue
            use = uses[skill_id]
            found.append(
                Candidate(
                    resource_type="skill",
                    resource_id=skill_id,
                    reason_key="not_loaded",
                    params={
                        "since": use.unused_since.isoformat(),
                        "days": (rule_input.now - use.unused_since).days,
                        "last_loaded_at": None
                        if use.last_used_at is None
                        else use.last_used_at.isoformat(),
                        "agents": len(agents),
                    },
                    belongs_to=tuple(("agent", agent_id) for agent_id in sorted(agents)),
                )
            )
        return found


class ForkUnused:
    """A fork older than 30 days that no run served and no agent reads → suggest archiving it.

    The same test the skill's fork list marks a fork with, with an agent's draft
    counted as reading it too, since archiving is refused while one does. It
    follows the skill threshold's switch and keeps its own fixed age. A fork is
    never deleted, so it is never suggested for deletion. A fork with no version
    of its own serves its base, a main-line version, and a run records only the
    version it was served, so whether that fork was used is not known and it is
    never suggested.
    """

    key = "fork_unused"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        if not rule_input.settings.skill.enabled:
            return []
        since = rule_input.now - ARCHIVE_AFTER
        forks = await housekeeping_repo.forks_created_before(
            rule_input.db, organization_id=rule_input.organization_id, cutoff=since
        )
        served = await skill_version_repo.forks_served_since(
            rule_input.db,
            organization_id=rule_input.organization_id,
            fork_ids=[fork.id for fork in forks],
            since=since,
        )
        idle = [
            fork for fork in forks if fork.latest_version_id is not None and fork.id not in served
        ]
        skills = {
            skill.id: skill
            for skill in await housekeeping_repo.resources(
                rule_input.db,
                organization_id=rule_input.organization_id,
                resource_type="skill",
                ids=list({fork.skill_id for fork in idle}),
            )
            if isinstance(skill, Skill)
        }
        read = await SkillAgentService(rule_input.db).forks_read(
            rule_input.organization_id, sorted(skills)
        )
        found: list[Candidate] = []
        for fork in idle:
            if fork.id in read:
                continue
            skill = skills[fork.skill_id]
            found.append(
                Candidate(
                    resource_type="skill_fork",
                    resource_id=fork.id,
                    reason_key="fork_unused",
                    params={
                        "skill_id": str(fork.skill_id),
                        "skill_name": skill.name,
                        "created_at": fork.created_at.isoformat(),
                        "days": ARCHIVE_AFTER.days,
                    },
                    belongs_to=(("skill", fork.skill_id),),
                )
            )
        return found
