"""The GitHub folders skills follow (PostgreSQL async).

A read for a request or a decision takes the organization and filters on it. The two
that find what a scheduled check has to read do not: one branch is read once for every
organization that follows it, and each skill is then written under its own.
"""

from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer, undefer

from app.db.models.skill import Skill
from app.db.models.skill_github import AutoPublish, SkillGitHubSource


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    skill_id: UUID,
    repository: str,
    repository_id: int,
    branch: str,
    path: str,
    commit_sha: str,
    last_checked_at: datetime,
    next_check_at: datetime,
) -> SkillGitHubSource:
    source = SkillGitHubSource(
        organization_id=organization_id,
        skill_id=skill_id,
        repository=repository,
        repository_id=repository_id,
        branch=branch,
        path=path,
        commit_sha=commit_sha,
        last_checked_at=last_checked_at,
        next_check_at=next_check_at,
    )
    db.add(source)
    await db.flush()
    await db.refresh(source)
    return source


async def get(
    db: AsyncSession, skill_id: UUID, *, organization_id: UUID, with_candidate: bool = False
) -> SkillGitHubSource | None:
    """What the skill follows, read afresh: a writer holds the skill's lock, not this row's.

    Without `with_candidate`, reading the waiting update's text raises.
    """
    query = (
        select(SkillGitHubSource)
        .where(
            SkillGitHubSource.skill_id == skill_id,
            SkillGitHubSource.organization_id == organization_id,
        )
        .execution_options(populate_existing=True)
    )
    if with_candidate:
        query = query.options(undefer(SkillGitHubSource.candidate))
    return (await db.execute(query)).scalar_one_or_none()


async def get_many(
    db: AsyncSession, skill_ids: Collection[UUID], *, organization_id: UUID
) -> dict[UUID, SkillGitHubSource]:
    """What each of these skills follows; one that follows nothing is left out."""
    if not skill_ids:
        return {}
    result = await db.execute(
        select(SkillGitHubSource).where(
            SkillGitHubSource.skill_id.in_(list(skill_ids)),
            SkillGitHubSource.organization_id == organization_id,
        )
    )
    return {source.skill_id: source for source in result.scalars().all()}


def needing_attention_select(*, organization_id: UUID) -> Select[tuple[SkillGitHubSource, str]]:
    """Product-only `Select` of followed skills that wait for somebody.

    Joins `Skill` so `AuthorizationService.filter_query(..., Action.SKILLS_VIEW, q)`
    can AND the skill list predicate. No skill's text is read, nor the waiting
    update's.
    """
    return cast(
        Select[tuple[SkillGitHubSource, str]],
        select(SkillGitHubSource, Skill.name)
        .options(defer(SkillGitHubSource.candidate))
        .join(Skill, Skill.id == SkillGitHubSource.skill_id)
        .where(
            Skill.organization_id == organization_id,
            or_(
                SkillGitHubSource.candidate_sha.is_not(None),
                SkillGitHubSource.error.is_not(None),
                SkillGitHubSource.auto_publish == AutoPublish.PAUSED.value,
            ),
        )
        .order_by(Skill.name),
    )


async def needing_attention(
    db: AsyncSession,
    query: Select[tuple[SkillGitHubSource, str]],
    *,
    limit: int,
) -> tuple[Sequence[tuple[SkillGitHubSource, str]], int]:
    """The skills with an update waiting, a failed check or publishing paused, and their number."""
    counted = query.with_only_columns(SkillGitHubSource.skill_id).order_by(None)
    total = await db.scalar(select(func.count()).select_from(counted.subquery())) or 0
    rows = await db.execute(query.options(defer(SkillGitHubSource.candidate)).limit(limit))
    return cast(Sequence[tuple[SkillGitHubSource, str]], rows.tuples().all()), total


async def update(db: AsyncSession, *, source: SkillGitHubSource, values: dict[str, Any]) -> None:
    for field, value in values.items():
        setattr(source, field, value)
    await db.flush()


async def delete(db: AsyncSession, source: SkillGitHubSource) -> None:
    await db.delete(source)
    await db.flush()


async def due_branches(db: AsyncSession, *, now: datetime, limit: int) -> list[tuple[str, str]]:
    """The branches some skill is due a check of, longest waiting first."""
    result = await db.execute(
        select(SkillGitHubSource.repository, SkillGitHubSource.branch)
        .where(SkillGitHubSource.next_check_at <= now)
        .group_by(SkillGitHubSource.repository, SkillGitHubSource.branch)
        .order_by(func.min(SkillGitHubSource.next_check_at))
        .limit(limit)
    )
    return list(result.tuples().all())


async def followers(
    db: AsyncSession, *, repository: str, branch: str
) -> Sequence[tuple[SkillGitHubSource, str]]:
    """Every skill following the branch, in every organization, with its name."""
    result = await db.execute(
        select(SkillGitHubSource, Skill.name)
        .join(Skill, Skill.id == SkillGitHubSource.skill_id)
        .where(SkillGitHubSource.repository == repository, SkillGitHubSource.branch == branch)
        .order_by(SkillGitHubSource.organization_id, SkillGitHubSource.path)
    )
    return result.tuples().all()
