"""Who may read the text a skill search wrote.

A search writes its variants, and so the attempt's text, from one agent's dataset
questions and reference answers. That text goes only to someone who passes every
gate of starting the search: edit access to the skill, `runs:view`, and the right to
run the agent and its dataset. The session and the skill check read it through the
same rule, so neither shows what the other withholds.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.permissions import AuthContext, Perm
from app.db.models.dataset import Dataset
from app.db.models.skill import Skill
from app.db.models.skill_improvement import SkillSearchProgress
from app.repositories import agent_repo, dataset_repo
from app.services.access import AGENT, SKILL, resolve_access
from app.services.dataset import DatasetService


async def runs_dataset(db: AsyncSession, ctx: AuthContext, dataset: Dataset) -> bool:
    """Whether the caller may run the dataset."""
    try:
        await DatasetService(db).get(ctx, dataset.id, perm=Perm.DATASETS_RUN)
    except AuthorizationError, NotFoundError:
        return False
    return True


async def runs_search_source(
    db: AsyncSession, ctx: AuthContext, search: SkillSearchProgress | None
) -> bool:
    """Whether the caller may run the agent and the dataset a begun search answers from;
    edit access to the skill and `runs:view` are the caller's to have checked already."""
    target = None if search is None else search.get("target")
    if target is None:
        return False
    agent = await agent_repo.get(db, UUID(target["agent_id"]), organization_id=ctx.organization_id)
    if agent is None or not await resolve_access(
        db, ctx, agent, Perm.AGENTS_RUN, resource_type=AGENT
    ):
        return False
    dataset = await dataset_repo.get(
        db, UUID(target["dataset_id"]), organization_id=ctx.organization_id
    )
    return dataset is not None and await runs_dataset(db, ctx, dataset)


async def may_read_text(
    db: AsyncSession, ctx: AuthContext, skill: Skill, search: SkillSearchProgress | None
) -> bool:
    """Whether the caller may read an attempt's text: a begun search's only with every gate
    of starting it, any other attempt's always."""
    if search is None or search.get("target") is None:
        return True
    return (
        ctx.has(Perm.RUNS_VIEW)
        and await resolve_access(db, ctx, skill, Perm.SKILLS_EDIT, resource_type=SKILL)
        and await runs_search_source(db, ctx, search)
    )
