"""Who may read the text a skill search wrote.

A search writes its variants, and so the attempt's text, from one agent's dataset
questions and reference answers. That text goes only to someone who passes every
gate of starting the search: edit access to the skill, `runs:view`, and the right to
run the agent and its dataset. The session and the skill check read it through the
same rule, so neither shows what the other withholds; a check keeps the search's
source on its own row, so one a recheck replaced is gated as well.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.dataset import Dataset
from app.db.models.skill import Skill
from app.db.models.skill_check import SearchSource
from app.db.models.skill_improvement import SkillSearchProgress
from app.repositories import agent_repo, dataset_repo
from app.services.authz import (
    Action,
    AgentTarget,
    AuthorizationService,
    PrincipalService,
    SkillTarget,
)
from app.services.dataset import DatasetService


async def runs_dataset(db: AsyncSession, ctx: AuthContext, dataset: Dataset) -> bool:
    """Whether the caller may run the dataset."""
    try:
        await DatasetService(db).get(ctx, dataset.id, perm=Perm.DATASETS_RUN)
    except AuthorizationError, NotFoundError:
        return False
    return True


def source_of(search: SkillSearchProgress | None) -> SearchSource | None:
    """The agent and dataset a begun search answers from; `None` before it began."""
    target = None if search is None else search.get("target")
    if target is None:
        return None
    return SearchSource(agent_id=target["agent_id"], dataset_id=target["dataset_id"])


async def runs_search_source(db: AsyncSession, ctx: AuthContext, source: SearchSource) -> bool:
    """Whether the caller may run the agent and the dataset a search answers from; edit
    access to the skill and `runs:view` are the caller's to have checked already."""
    agent = await agent_repo.get(db, UUID(source["agent_id"]), organization_id=ctx.organization_id)
    if agent is None:
        return False
    decision = await AuthorizationService(db).authorize(
        PrincipalService.context_facts(ctx),
        Action.AGENTS_RUN,
        AgentTarget(agent_id=agent.id, row=agent),
    )
    if not decision.allowed:
        return False
    dataset = await dataset_repo.get(
        db, UUID(source["dataset_id"]), organization_id=ctx.organization_id
    )
    return dataset is not None and await runs_dataset(db, ctx, dataset)


async def may_read_text(
    db: AsyncSession, ctx: AuthContext, skill: Skill, source: SearchSource | None
) -> bool:
    """Whether the caller may read a text: one a search wrote only with every gate of
    starting that search, any other always."""
    if source is None:
        return True
    decision = await AuthorizationService(db).authorize(
        PrincipalService.context_facts(ctx),
        Action.SKILLS_EDIT,
        SkillTarget(skill_id=skill.id, row=skill),
    )
    return (
        PrincipalService.holds(ctx, Perm.RUNS_VIEW)
        and decision.allowed
        and await runs_search_source(db, ctx, source)
    )
