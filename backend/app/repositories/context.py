"""Context-file repository (PostgreSQL async).

Listing builds a product `Select`; view reach is applied by
`AuthorizationService.filter_query`.
"""

from collections.abc import Sequence
from typing import Literal
from uuid import UUID

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.context import ContextFile
from app.db.models.resource_grant import Visibility
from app.repositories._search import contains_ci
from app.repositories._visibility import shared_with_caller

ContextSort = Literal["name", "updated"]


async def get(db: AsyncSession, context_id: UUID, *, organization_id: UUID) -> ContextFile | None:
    result = await db.execute(
        select(ContextFile).where(
            ContextFile.id == context_id, ContextFile.organization_id == organization_id
        )
    )
    return result.scalar_one_or_none()


async def get_by_library_key(
    db: AsyncSession, *, organization_id: UUID, key: str
) -> ContextFile | None:
    return await db.scalar(
        select(ContextFile).where(
            ContextFile.organization_id == organization_id, ContextFile.library_key == key
        )
    )


async def get_by_name(db: AsyncSession, name: str, *, organization_id: UUID) -> ContextFile | None:
    result = await db.execute(
        select(ContextFile).where(
            ContextFile.name == name, ContextFile.organization_id == organization_id
        )
    )
    return result.scalar_one_or_none()


async def get_many(
    db: AsyncSession, context_ids: list[UUID], *, organization_id: UUID
) -> dict[UUID, ContextFile]:
    """Fetch several files at once - one query per run, not one per binding."""
    if not context_ids:
        return {}
    result = await db.execute(
        select(ContextFile).where(
            ContextFile.id.in_(context_ids), ContextFile.organization_id == organization_id
        )
    )
    return {file.id: file for file in result.scalars().all()}


def _order_by(sort: ContextSort):
    return (
        (
            func.coalesce(ContextFile.updated_at, ContextFile.created_at).desc(),
            ContextFile.name.asc(),
        )
        if sort == "updated"
        else (ContextFile.name.asc(),)
    )


def listing_select(
    *,
    organization_id: UUID,
    user_id: UUID,
    shared_with_me: bool = False,
    shared_org_ids: Sequence[UUID] = (),
    search: str | None = None,
    only_ids: Sequence[UUID] | None = None,
    sort: ContextSort = "name",
) -> Select[ContextFile]:
    """Product-only `Select` for context listing (no see-all / grant view authz).

    Pair with `AuthorizationService.filter_query(principal, Action.CONTEXT_VIEW, q)`.
    `shared_with_me` is a product narrowing; grant ids feed that clause only.
    """
    where = [ContextFile.organization_id == organization_id]
    if shared_with_me:
        where.append(
            shared_with_caller(
                ContextFile.owner_user_id,
                ContextFile.visibility,
                ContextFile.id,
                user_id=user_id,
                shared_ids=shared_org_ids,
            )
        )
    if search:
        where.append(
            or_(
                contains_ci(ContextFile.name, search),
                contains_ci(ContextFile.description, search),
            )
        )
    if only_ids is not None:
        where.append(ContextFile.id.in_(only_ids))
    return select(ContextFile).where(*where).order_by(*_order_by(sort))


async def page_listing(
    db: AsyncSession,
    query: Select[ContextFile],
    *,
    skip: int,
    limit: int,
) -> tuple[list[ContextFile], int]:
    """Page and count an already-scoped context listing `Select`."""
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    result = await db.execute(query.offset(skip).limit(limit))
    return list(result.scalars().all()), total


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    owner_user_id: UUID | None,
    name: str,
    description: str | None,
    content: str,
    content_format: str,
    mode: str,
    visibility: str = Visibility.PRIVATE.value,
) -> ContextFile:
    file = ContextFile(
        organization_id=organization_id,
        owner_user_id=owner_user_id,
        name=name,
        description=description,
        content=content,
        format=content_format,
        mode=mode,
        visibility=visibility,
    )
    db.add(file)
    await db.flush()
    await db.refresh(file)
    return file


async def lock(db: AsyncSession, context_id: UUID, *, organization_id: UUID) -> ContextFile | None:
    """The file locked until the transaction ends, read afresh."""
    result = await db.execute(
        select(ContextFile)
        .where(ContextFile.id == context_id, ContextFile.organization_id == organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def update(db: AsyncSession, *, file: ContextFile, update_data: dict) -> ContextFile:
    for field, value in update_data.items():
        setattr(file, field, value)
    db.add(file)
    await db.flush()
    await db.refresh(file)
    return file


async def delete(db: AsyncSession, file: ContextFile) -> None:
    await db.delete(file)
    await db.flush()
