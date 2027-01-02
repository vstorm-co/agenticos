"""Current dataset and skill access for criterion evidence, batched across readers' rows."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Perm
from app.repositories import eval_run_repo, skill_repo
from app.services.authz import Action, AuthorizationService, PrincipalService
from app.services.authz.types import Principal


async def criterion_source_access(
    db: AsyncSession,
    ctx: Principal,
    *,
    dataset_ids: set[UUID],
    skill_ids: set[UUID],
) -> tuple[set[UUID], set[UUID]]:
    """Readable datasets and named owners; no grade access without runs:view."""
    if not PrincipalService.holds(ctx, Perm.RUNS_VIEW) or not dataset_ids:
        return set(), set()
    datasets = await eval_run_repo.datasets(
        db, sorted(dataset_ids), organization_id=ctx.organization_id
    )
    principal = ctx
    visible = await AuthorizationService(db).accessible_ids(
        principal, Action.DATASETS_VIEW, list(datasets.values())
    )
    if not visible:
        return set(), set()
    return visible, await readable_criterion_skill_ids(db, ctx, skill_ids)


async def readable_criterion_skill_ids(
    db: AsyncSession, ctx: Principal, ids: set[UUID]
) -> set[UUID]:
    """Exact original skill identities; a reused name never revives old evidence."""
    if not ids:
        return set()
    skills = await skill_repo.get_many(db, sorted(ids), organization_id=ctx.organization_id)
    return await AuthorizationService(db).accessible_ids(
        ctx, Action.SKILLS_VIEW, list(skills.values())
    )
