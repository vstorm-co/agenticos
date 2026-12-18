"""Skill repository (PostgreSQL async).

Listing a skill is not a plain org filter: what a member sees depends on their
role scope and on what was shared with them, so `list_visible` takes the
predicate pieces the access layer resolved rather than re-deriving them here.
"""

from collections.abc import Collection, Sequence
from typing import Any, Literal, NamedTuple
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import raiseload, selectinload

from app.core.skill_files import ResourceEncoding
from app.db.models.resource_grant import Visibility
from app.db.models.skill import Skill, SkillResource
from app.repositories._search import contains_ci
from app.repositories._visibility import shared_with_caller, visible_to_caller

SkillSort = Literal["name", "updated"]


async def get(db: AsyncSession, skill_id: UUID, *, organization_id: UUID) -> Skill | None:
    result = await db.execute(
        select(Skill).where(Skill.id == skill_id, Skill.organization_id == organization_id)
    )
    return result.scalar_one_or_none()


async def get_metadata(db: AsyncSession, skill_id: UUID, *, organization_id: UUID) -> Skill | None:
    """Resolve identity, ownership and the main body without loading every file."""
    result = await db.execute(
        select(Skill)
        .where(Skill.id == skill_id, Skill.organization_id == organization_id)
        .options(raiseload(Skill.resources))
    )
    return result.scalar_one_or_none()


async def get_by_name(db: AsyncSession, name: str, *, organization_id: UUID) -> Skill | None:
    result = await db.execute(
        select(Skill).where(Skill.name == name, Skill.organization_id == organization_id)
    )
    return result.scalar_one_or_none()


async def get_by_names(
    db: AsyncSession, names: set[str], *, organization_id: UUID
) -> dict[str, Skill]:
    """Resolve stored display names within one tenant, in one query."""
    result = await db.execute(
        select(Skill).where(Skill.name.in_(names), Skill.organization_id == organization_id)
    )
    return {skill.name: skill for skill in result.scalars().all()}


async def lock(db: AsyncSession, skill_id: UUID) -> Skill | None:
    """The skill locked against other writers until the transaction ends, read afresh
    with its files.

    `FOR NO KEY UPDATE`, the lock an update of the row takes anyway: it serializes
    edits and decisions on the skill and leaves `hold` free, so an edit never waits on
    an agent binding the skill, nor that agent's save on the edit.
    """
    result = await db.execute(
        select(Skill)
        .where(Skill.id == skill_id)
        .options(selectinload(Skill.resources))
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def lock_for_delete(db: AsyncSession, skill_id: UUID) -> None:
    """Lock the skill as its delete will, before the delete's in-use check.

    `FOR UPDATE` waits for every `hold`, so a binding written meanwhile is committed,
    and seen by the check, before the check runs.
    """
    await db.execute(select(Skill.id).where(Skill.id == skill_id).with_for_update())


async def hold(db: AsyncSession, skill_ids: Collection[UUID], *, organization_id: UUID) -> None:
    """Keep these skills from being deleted until the transaction ends.

    `FOR KEY SHARE`: a delete waits for it, and it waits for a delete in progress, so
    a binding written now is either seen by the delete's in-use check or written
    after the skill is gone. It does not wait for an edit of the skill. Ids that name
    no skill of the organization are skipped.
    """
    if not skill_ids:
        return
    await db.execute(
        select(Skill.id)
        .where(Skill.id.in_(list(skill_ids)), Skill.organization_id == organization_id)
        .with_for_update(read=True, key_share=True)
    )


async def get_many(
    db: AsyncSession, skill_ids: list[UUID], *, organization_id: UUID
) -> dict[UUID, Skill]:
    """Fetch several skills at once - one query per run, not one per binding."""
    if not skill_ids:
        return {}
    result = await db.execute(
        select(Skill).where(Skill.id.in_(skill_ids), Skill.organization_id == organization_id)
    )
    return {skill.id: skill for skill in result.scalars().all()}


def _product_where(
    *,
    organization_id: UUID,
    user_id: UUID,
    shared_with_me: bool,
    shared_org_ids: Sequence[UUID],
    search: str | None,
    categories: Sequence[str] | None,
    only_ids: Sequence[UUID] | None,
) -> list[ColumnElement[bool]]:
    """Product filters for skill listing; visibility reach is engine-owned via `filter_query`."""
    where: list[ColumnElement[bool]] = [Skill.organization_id == organization_id]
    if shared_with_me:
        where.append(
            shared_with_caller(
                Skill.owner_user_id,
                Skill.visibility,
                Skill.id,
                user_id=user_id,
                shared_ids=shared_org_ids,
            )
        )
    if search:
        where.append(
            or_(
                contains_ci(Skill.name, search),
                contains_ci(Skill.description, search),
            )
        )
    if categories:
        where.append(
            func.lower(func.trim(Skill.category)).in_(
                sorted({category.strip().lower() for category in categories})
            )
        )
    if only_ids is not None:
        where.append(Skill.id.in_(only_ids))
    return where


def listing_select(
    *,
    organization_id: UUID,
    user_id: UUID,
    shared_with_me: bool = False,
    shared_org_ids: Sequence[UUID] = (),
    search: str | None = None,
    categories: Sequence[str] | None = None,
    only_ids: Sequence[UUID] | None = None,
    sort: SkillSort = "name",
) -> Select[Skill]:
    """Product-only `Select` for skill listing (no see-all / grant authz except `shared_with_me`).

    Pair with `AuthorizationService.filter_query(principal, Action.SKILLS_VIEW, q)`
    when `shared_with_me` is False.
    """
    where = _product_where(
        organization_id=organization_id,
        user_id=user_id,
        shared_with_me=shared_with_me,
        shared_org_ids=shared_org_ids,
        search=search,
        categories=categories,
        only_ids=only_ids,
    )
    return select(Skill).where(*where).order_by(*_order_by(sort))


def listing_keys_select(
    *,
    organization_id: UUID,
    user_id: UUID,
    shared_with_me: bool = False,
    shared_org_ids: Sequence[UUID] = (),
    search: str | None = None,
    categories: Sequence[str] | None = None,
    only_ids: Sequence[UUID] | None = None,
    sort: SkillSort = "name",
) -> Select[UUID, str, str | None, str]:
    """Like `listing_select` but only the columns arranging a listing needs."""
    where = _product_where(
        organization_id=organization_id,
        user_id=user_id,
        shared_with_me=shared_with_me,
        shared_org_ids=shared_org_ids,
        search=search,
        categories=categories,
        only_ids=only_ids,
    )
    return (
        select(Skill.id, Skill.name, Skill.category, Skill.visibility)
        .where(*where)
        .order_by(*_order_by(sort))
    )


async def page_listing(
    db: AsyncSession,
    query: Select[Skill],
    *,
    skip: int,
    limit: int,
) -> tuple[list[Skill], int]:
    """Page and count an already-scoped skill listing `Select`."""
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    result = await db.execute(query.offset(skip).limit(limit))
    return list(result.scalars().all()), total


async def list_categories_for_listing(db: AsyncSession, query: Select[Skill]) -> list[str]:
    """Distinct categories among rows in an already-scoped listing `Select`."""
    visible = query.subquery()
    result = await db.execute(
        select(visible.c.category)
        .where(visible.c.category.is_not(None))
        .distinct()
        .order_by(visible.c.category.asc())
    )
    return [category for category in result.scalars().all() if category is not None]


async def list_visible(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    see_all: bool,
    shared_ids: list[UUID],
    shared_with_me: bool = False,
    search: str | None = None,
    categories: Sequence[str] | None = None,
    only_ids: Sequence[UUID] | None = None,
    sort: SkillSort = "name",
    skip: int = 0,
    limit: int = 50,
) -> tuple[list[Skill], int]:
    """The skills one member may see, filtered and paged, with the unpaged total.

    Args:
        see_all: True when the caller's role reaches the whole organization;
            the ownership predicate is then skipped entirely.
        shared_ids: Skill ids explicitly shared with this member.
        shared_with_me: Narrow to rows deliberately shared with the caller -
            org-visible or explicitly granted, and not their own - whatever
            the role's scope.
        only_ids: Narrow to these rows, on top of the visibility rules - the
            skills shared with one group, or the ones in one section of an
            arranged listing.

    The total is what a pager needs and a page cannot supply: "showing 50 of 50"
    and "50 of 380" are the same list until somebody counts the rest.
    """
    where = _visible_where(
        organization_id=organization_id,
        user_id=user_id,
        see_all=see_all,
        shared_ids=shared_ids,
        shared_with_me=shared_with_me,
        search=search,
        categories=categories,
        only_ids=only_ids,
    )
    items = await db.execute(
        select(Skill).where(*where).order_by(*_order_by(sort)).offset(skip).limit(limit)
    )
    total = await db.scalar(select(func.count(Skill.id)).where(*where))
    return list(items.scalars().all()), total or 0


class SkillKey(NamedTuple):
    """What arranging a listing needs of a skill - no body, no files."""

    id: UUID
    name: str
    category: str | None
    visibility: str


async def list_visible_keys(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    see_all: bool,
    shared_ids: list[UUID],
    shared_with_me: bool = False,
    search: str | None = None,
    categories: Sequence[str] | None = None,
    only_ids: Sequence[UUID] | None = None,
    sort: SkillSort = "name",
) -> list[SkillKey]:
    """Every skill `list_visible` would page through, unpaged and in its order.

    The same predicate as `list_visible`, so an arranged listing counts exactly
    the rows the flat one would show. Light columns only: sorting a whole
    library into sections needs names and shelves, not bodies.
    """
    where = _visible_where(
        organization_id=organization_id,
        user_id=user_id,
        see_all=see_all,
        shared_ids=shared_ids,
        shared_with_me=shared_with_me,
        search=search,
        categories=categories,
        only_ids=only_ids,
    )
    result = await db.execute(
        select(Skill.id, Skill.name, Skill.category, Skill.visibility)
        .where(*where)
        .order_by(*_order_by(sort))
    )
    return [SkillKey(*row) for row in result.tuples().all()]


def _visible_where(
    *,
    organization_id: UUID,
    user_id: UUID,
    see_all: bool,
    shared_ids: list[UUID],
    shared_with_me: bool,
    search: str | None,
    categories: Sequence[str] | None,
    only_ids: Sequence[UUID] | None,
) -> list[ColumnElement[bool]]:
    """The listing's predicate.

    Search covers the name and the description because those are the two things
    a person remembers about a skill - the body is what the *model* reads, and
    matching on it would return rows whose visible text explains nothing about
    why they matched. A category, by contrast, is a shelf: it matches whole or
    not at all, though in any letter case and around any stray spaces, since
    `Security` and `security ` are one shelf typed twice.
    """
    where: list[ColumnElement[bool]] = [Skill.organization_id == organization_id]
    if shared_with_me:
        where.append(
            shared_with_caller(
                Skill.owner_user_id,
                Skill.visibility,
                Skill.id,
                user_id=user_id,
                shared_ids=shared_ids,
            )
        )
    elif not see_all:
        where.append(
            visible_to_caller(
                Skill.owner_user_id,
                Skill.visibility,
                Skill.id,
                user_id=user_id,
                shared_ids=shared_ids,
            )
        )
    if search:
        where.append(
            or_(
                contains_ci(Skill.name, search),
                contains_ci(Skill.description, search),
            )
        )
    if categories:
        where.append(
            func.lower(func.trim(Skill.category)).in_(
                sorted({category.strip().lower() for category in categories})
            )
        )
    if only_ids is not None:
        where.append(Skill.id.in_(only_ids))
    return where


def _order_by(sort: SkillSort) -> tuple[ColumnElement[Any], ...]:
    """The listing's order.

    Sorting by "updated" falls back to `created_at` because `updated_at` is
    null until the first edit - a skill written yesterday and never touched is
    more recent than one rewritten last month, and a null sorted last would
    say otherwise.
    """
    if sort == "updated":
        return (func.coalesce(Skill.updated_at, Skill.created_at).desc(), Skill.name.asc())
    return (Skill.name.asc(),)


async def list_categories(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    see_all: bool,
    shared_ids: list[UUID],
    shared_with_me: bool = False,
    only_ids: Sequence[UUID] | None = None,
) -> list[str]:
    """Every distinct category among the skills one member may see, for the listing's filter.

    Drawn through `list_visible`'s own predicate, so a private skill the caller
    cannot open never lends its shelf name to the filter. Independent of paging
    and search on purpose: a chip that disappears because the current page
    happens not to show its skills is a filter nobody can use to get back.
    """
    where = _visible_where(
        organization_id=organization_id,
        user_id=user_id,
        see_all=see_all,
        shared_ids=shared_ids,
        shared_with_me=shared_with_me,
        search=None,
        categories=None,
        only_ids=only_ids,
    )
    result = await db.execute(
        select(Skill.category)
        .where(*where, Skill.category.is_not(None))
        .distinct()
        .order_by(Skill.category.asc())
    )
    return [category for category in result.scalars().all() if category is not None]


async def list_names(db: AsyncSession, *, organization_id: UUID) -> set[str]:
    """Every skill name in one organization - what the catalog top-up compares against."""
    result = await db.execute(select(Skill.name).where(Skill.organization_id == organization_id))
    return set(result.scalars().all())


async def ids_by_name(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID,
    see_all: bool,
    shared_ids: Sequence[UUID],
) -> dict[str, UUID]:
    """Visible skill identities for installed gallery markers, never another person's private copy."""
    statement = select(Skill.name, Skill.id).where(Skill.organization_id == organization_id)
    if not see_all:
        statement = statement.where(
            visible_to_caller(
                Skill.owner_user_id,
                Skill.visibility,
                Skill.id,
                user_id=user_id,
                shared_ids=shared_ids,
            )
        )
    result = await db.execute(statement)
    return dict(result.tuples().all())


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    owner_user_id: UUID | None,
    name: str,
    description: str,
    content: str,
    category: str | None = None,
    visibility: str = Visibility.PRIVATE.value,
    library_fingerprint: str | None = None,
    manifest_metadata: dict[str, JsonValue] | None = None,
) -> Skill:
    skill = Skill(
        organization_id=organization_id,
        owner_user_id=owner_user_id,
        name=name,
        description=description,
        content=content,
        category=category,
        visibility=visibility,
        library_fingerprint=library_fingerprint,
        manifest_metadata=manifest_metadata or {},
    )
    db.add(skill)
    await db.flush()
    await db.refresh(skill)
    return skill


async def update(db: AsyncSession, *, skill: Skill, update_data: dict[str, Any]) -> Skill:
    for field, value in update_data.items():
        setattr(skill, field, value)
    db.add(skill)
    await db.flush()
    await db.refresh(skill)
    return skill


async def delete(db: AsyncSession, skill: Skill) -> None:
    await db.delete(skill)
    await db.flush()


async def get_resource(
    db: AsyncSession, resource_id: UUID, *, skill_id: UUID
) -> SkillResource | None:
    """One of a skill's files, scoped to the skill that owns it.

    Scoped rather than looked up by id alone: the caller has already proved it
    may reach the *skill*, and a resource id that belongs to another one must
    not be readable through it.
    """
    result = await db.execute(
        select(SkillResource).where(
            SkillResource.id == resource_id, SkillResource.skill_id == skill_id
        )
    )
    return result.scalar_one_or_none()


async def get_resource_by_name(
    db: AsyncSession, name: str, *, skill_id: UUID
) -> SkillResource | None:
    result = await db.execute(
        select(SkillResource).where(SkillResource.skill_id == skill_id, SkillResource.name == name)
    )
    return result.scalar_one_or_none()


async def create_resource(
    db: AsyncSession,
    *,
    skill_id: UUID,
    name: str,
    description: str | None,
    content: str,
    encoding: ResourceEncoding = "utf8",
) -> SkillResource:
    resource = SkillResource(
        skill_id=skill_id, name=name, description=description, content=content, encoding=encoding
    )
    db.add(resource)
    await db.flush()
    await db.refresh(resource)
    return resource


async def update_resource(
    db: AsyncSession, *, resource: SkillResource, update_data: dict[str, Any]
) -> SkillResource:
    for field, value in update_data.items():
        setattr(resource, field, value)
    db.add(resource)
    await db.flush()
    await db.refresh(resource)
    return resource


async def delete_resource(db: AsyncSession, resource: SkillResource) -> None:
    await db.delete(resource)
    await db.flush()
