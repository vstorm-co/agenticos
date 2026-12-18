"""The agent's skills as an Improve session on the agent found them, and the hand-off to a skill.

Agent Improve never changes a skill: a skill is shared, and an edit made for one
agent reaches every agent reading the same line. Where its improver found the
fault in a skill, the session lists the skill with the problems and how far the
agent's version is behind main, and a skill's own Improve starts from them -
on the fork the agent follows, or on main.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.spec import AgentSpec
from app.core.exceptions import BadRequestError
from app.core.permissions import AuthContext
from app.db.models.agent import Agent
from app.db.models.authoring import AuthoringRequest
from app.db.models.skill import Skill
from app.repositories import agent_repo, authoring_repo, eval_run_repo, skill_repo
from app.schemas.authoring import EvidenceItemRead
from app.schemas.improvement import (
    ImprovementSkill,
    ImprovementSkillNewVersion,
    ImprovementSkillProblem,
    ImprovementSkills,
)
from app.schemas.skill_version import SkillAgentList, SkillBindingRead
from app.services.authz import Action, AuthorizationService, PrincipalService, SkillTarget
from app.services.dataset import redact_credentials
from app.services.skill_agents import SkillAgentService, lines_of


@dataclass(frozen=True)
class SkillSeed:
    """What a skill's Improve starts from when an agent's session hands a skill over.

    Attributes:
        agent_id: The agent whose session found the problems.
        fork_id: The fork that agent follows, which the skill's Improve changes; `None`
            for main, where a pinned agent's problems go too.
        run_ids: The runs the problems cite.
        problems: What the agent's improver found wrong in the skill.
        quotes: The checked quotes those problems cite.
        withheld: Problems left out because an answer they cite is to a question
            the skill's check measures on.
    """

    agent_id: UUID
    fork_id: UUID | None
    run_ids: list[UUID]
    problems: list[str]
    quotes: list[str]
    withheld: int = 0


def problems_of(
    requests: Sequence[AuthoringRequest], skill_id: UUID
) -> list[ImprovementSkillProblem]:
    """The problems a session's attempts found in one skill, newest first, each once."""
    found: dict[str, ImprovementSkillProblem] = {}
    for request in requests:
        for item in (request.report or {}).get("skill_problems", []):
            if item["skill_id"] != str(skill_id) or item["problem"] in found:
                continue
            found[item["problem"]] = ImprovementSkillProblem(
                problem=redact_credentials(item["problem"])[0] or "",
                evidence=[
                    EvidenceItemRead.model_validate(
                        {**quote, "quote": redact_credentials(quote.get("quote"))[0]}
                    )
                    for quote in item["evidence"]
                ],
            )
    return list(found.values())


class ImprovementSkillService:
    """Reads a session's skills and builds the seed a skill's Improve starts from."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def read(
        self, ctx: AuthContext, agent: Agent, improvement_run_id: UUID
    ) -> ImprovementSkills:
        """Every skill the agent's draft reads that the caller may see, with what was found.

        A skill the caller may not see is left out, as if the agent had none.
        """
        spec = AgentSpec.model_validate(agent.draft_spec)
        rows = await skill_repo.get_many(
            self.db, spec.skill_ids, organization_id=ctx.organization_id
        )
        visible = await AuthorizationService(self.db).accessible_ids(
            PrincipalService.context_facts(ctx), Action.SKILLS_VIEW, list(rows.values())
        )
        requests = await authoring_repo.requests_of_improvement(
            self.db, improvement_run_id, organization_id=ctx.organization_id
        )
        items: list[ImprovementSkill] = []
        for skill_id in spec.skill_ids:
            skill = rows.get(skill_id)
            if skill is not None and skill.id in visible:
                items.append(await self._item(ctx, agent, skill, problems_of(requests, skill.id)))
        return ImprovementSkills(items=items)

    async def seed(
        self,
        ctx: AuthContext,
        agent: Agent,
        improvement_run_id: UUID,
        skill_id: UUID,
        *,
        base_version_id: UUID | None,
    ) -> SkillSeed:
        """The seed for a skill's Improve, from what this session found in that skill.

        The line is the one the session's agent version read - the one whose
        answers the problems quote - however the agent moved since. A session with
        no version to compare with takes the line the agent's served version reads,
        as the session's card shows it.

        A problem that cites an answer to a question the skill's check measures on -
        a stored held-out case, a question of a skill's own test set - is left out
        whole, counted in `withheld`: its wording was written from every answer it
        cites, so dropping the quote alone would still hand the skill's improver
        what its check then grades.

        Raises:
            NotFoundError: The caller may not see the skill.
            BadRequestError: The session found no problem in that skill.
        """
        requests = await authoring_repo.requests_of_improvement(
            self.db, improvement_run_id, organization_id=ctx.organization_id
        )
        problems = problems_of(requests, skill_id)
        if not problems:
            raise BadRequestError(
                message="This improvement found no problem in that skill",
                details={"skill_id": skill_id},
            )
        measured = await eval_run_repo.answers_to_measured_questions(
            self.db,
            list({item.run_id for problem in problems for item in problem.evidence}),
            organization_id=ctx.organization_id,
        )
        kept = [
            problem
            for problem in problems
            if not any(item.run_id in measured for item in problem.evidence)
        ]
        evidence = [item for problem in kept for item in problem.evidence]
        return SkillSeed(
            agent_id=agent.id,
            fork_id=await self._read_fork(ctx, agent, skill_id, base_version_id),
            run_ids=list(dict.fromkeys(item.run_id for item in evidence)),
            problems=[problem.problem for problem in kept],
            quotes=[item.quote for item in evidence if item.quote],
            withheld=len(problems) - len(kept),
        )

    async def _read_fork(
        self, ctx: AuthContext, agent: Agent, skill_id: UUID, base_version_id: UUID | None
    ) -> UUID | None:
        version = (
            None
            if base_version_id is None
            else await agent_repo.get_version(
                self.db, base_version_id, organization_id=ctx.organization_id
            )
        )
        if version is not None:
            lines = lines_of(version.spec, skill_id)
            return lines[0].fork_id if lines else None
        binding = _binding_of(await SkillAgentService(self.db).agents(ctx, skill_id), agent.id)
        return binding.fork.id if binding is not None and binding.fork is not None else None

    async def _item(
        self,
        ctx: AuthContext,
        agent: Agent,
        skill: Skill,
        problems: list[ImprovementSkillProblem],
    ) -> ImprovementSkill:
        listed = await SkillAgentService(self.db).agents(ctx, skill.id)
        binding = _binding_of(listed, agent.id)
        return ImprovementSkill(
            skill_id=skill.id,
            name=skill.name,
            binding=binding,
            agents_on_line=None if binding is None else _on_line(listed, binding),
            hidden_agents=listed.hidden,
            problems=problems,
            can_improve=(
                await AuthorizationService(self.db).authorize(
                    PrincipalService.context_facts(ctx),
                    Action.SKILLS_EDIT,
                    SkillTarget(skill_id=skill.id, row=skill),
                )
            ).allowed,
            update=None if binding is None else _update(listed, binding),
        )


def _binding_of(listed: SkillAgentList, agent_id: UUID) -> SkillBindingRead | None:
    """What the agent's served version reads - its draft's, while it has none served.

    The agent's own reading, before any of its inline specialists' rows.
    """
    rows = sorted(
        (row for row in listed.items if row.agent.id == agent_id),
        key=lambda row: row.via_specialist is not None,
    )
    return rows[0].binding if rows else None


def _on_line(listed: SkillAgentList, binding: SkillBindingRead) -> int:
    """How many listed agents an Improve of the skill would change: its fork's, or main's.

    An agent counts once, however many of its specialists read the line too.

    A pinned agent hands its problems to main, whose agents on main's newest version
    are the ones that change.
    """
    fork_id = binding.fork.id if binding.fork is not None else None
    return len(
        {
            row.agent.id
            for row in listed.items
            if not row.draft_only
            and (
                row.binding.state == "main"
                if fork_id is None
                else row.binding.fork is not None and row.binding.fork.id == fork_id
            )
        }
    )


def _update(listed: SkillAgentList, binding: SkillBindingRead) -> ImprovementSkillNewVersion | None:
    if binding.state == "main" or binding.behind_main == 0:
        return None
    return ImprovementSkillNewVersion(
        kind="update_pinned" if binding.state == "pinned" else "catch_up_fork",
        to_version=listed.main_latest.number,
    )
