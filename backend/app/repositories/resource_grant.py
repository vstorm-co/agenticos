"""ResourceGrant repository (PostgreSQL async)."""

from typing import Any, cast
from uuid import UUID

from sqlalchemy import ColumnElement, CursorResult, Delete, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.artifact import Artifact
from app.db.models.group import Group, GroupMember
from app.db.models.resource_grant import GRANT_ORDER, GrantLevel, ResourceGrant


async def _delete_rows(db: AsyncSession, statement: Delete) -> int:
    """Run a DELETE and report how many rows it removed.

    Both callers want that number and neither can read it off the declared type:
    `AsyncSession.execute` is typed to return `Result`, which has no
    `rowcount`, while a DML statement actually returns SQLAlchemy's
    `CursorResult`, which does. There is no overload to narrow on, so the one
    suppression that costs lives here rather than at each call site.
    """
    result = await db.execute(statement)
    await db.flush()
    return result.rowcount  # ty: ignore[missing-attribute]


def _reaches_member(organization_id: UUID, subject_user_id: UUID) -> ColumnElement[bool]:
    """A grant made to this person, or to a group of this organization they are in.

    The group half is a subquery rather than a list of ids read beforehand, so a
    membership removed in the same transaction is gone from the very next check
    and nothing about a group's size decides how large the statement is. It is
    scoped to `organization_id` on the group as well as on the grant: a grant row
    names a group, and a group from another tenant must reach nobody here even if
    a row somehow pointed at one.
    """
    groups_of_member = (
        select(GroupMember.group_id)
        .join(Group, Group.id == GroupMember.group_id)
        .where(GroupMember.user_id == subject_user_id, Group.organization_id == organization_id)
    )
    return or_(
        ResourceGrant.subject_user_id == subject_user_id,
        ResourceGrant.subject_group_id.in_(groups_of_member),
    )


async def get_level(
    db: AsyncSession,
    *,
    organization_id: UUID,
    subject_user_id: UUID,
    resource_type: str,
    resource_id: UUID,
    excluded_levels: frozenset[GrantLevel] = frozenset(),
) -> GrantLevel | None:
    """The best level this member holds on one resource, directly or through a group.

    A person can reach a row by several grants at once - their own, and one per
    group it was shared with - and the answer is the highest of them, for the
    same reason effective access is `max(role scope, grant)`: sharing more never
    means reaching less.
    """
    result = await db.execute(
        select(ResourceGrant.level).where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.resource_id == resource_id,
            _reaches_member(organization_id, subject_user_id),
        )
    )
    levels = [
        GrantLevel(level)
        for level in result.scalars().all()
        if GrantLevel(level) not in excluded_levels
    ]
    return max(levels, key=GRANT_ORDER.__getitem__) if levels else None


async def discussion_access(
    db: AsyncSession, organization_id: UUID, user_id: UUID, artifact_id: UUID
) -> set[str]:
    """Combine the member's direct and current group permissions, just like access to the page."""
    rows = await db.scalars(
        select(ResourceGrant.discussion).where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.resource_type == "artifact",
            ResourceGrant.resource_id == artifact_id,
            _reaches_member(organization_id, user_id),
        )
    )
    return {value for value in rows if value}


async def list_shared_ids(
    db: AsyncSession,
    *,
    organization_id: UUID,
    subject_user_id: UUID,
    resource_type: str,
    minimum_level: GrantLevel = GrantLevel.READ,
    excluded_levels: frozenset[GrantLevel] = frozenset(),
) -> list[UUID]:
    """Ids of one resource type shared with this member at `minimum_level` or above.

    Used to widen a listing query: a member sees their own rows plus these.
    Grants made to a group the member is in count exactly as their own do, and a
    row reached twice is listed once.
    """
    allowed = [
        level.value
        for level, rank in GRANT_ORDER.items()
        if rank >= GRANT_ORDER[minimum_level] and level not in excluded_levels
    ]
    result = await db.execute(
        select(ResourceGrant.resource_id)
        .where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.level.in_(allowed),
            _reaches_member(organization_id, subject_user_id),
        )
        .distinct()
    )
    return list(result.scalars().all())


async def list_for_resource(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
) -> list[ResourceGrant]:
    """Every grant on one resource - the Sharing panel's list."""
    result = await db.execute(
        select(ResourceGrant)
        .where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.resource_id == resource_id,
        )
        .order_by(ResourceGrant.created_at.asc())
    )
    return list(result.scalars().all())


async def upsert(
    db: AsyncSession,
    *,
    organization_id: UUID,
    subject_user_id: UUID,
    resource_type: str,
    resource_id: UUID,
    level: GrantLevel,
    created_by_user_id: UUID | None = None,
    discussion: str | None = None,
) -> ResourceGrant:
    """Share a resource with a member, replacing any existing level."""
    result = await db.execute(
        select(ResourceGrant).where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.subject_user_id == subject_user_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.resource_id == resource_id,
        )
    )
    grant = result.scalar_one_or_none()
    if grant is None:
        grant = ResourceGrant(
            organization_id=organization_id,
            subject_user_id=subject_user_id,
            resource_type=resource_type,
            resource_id=resource_id,
            level=level.value,
            created_by_user_id=created_by_user_id,
        )
        db.add(grant)
    else:
        grant.level = level.value
    grant.discussion = discussion
    await db.flush()
    await db.refresh(grant)
    return grant


async def revoke(
    db: AsyncSession,
    *,
    organization_id: UUID,
    subject_user_id: UUID,
    resource_type: str,
    resource_id: UUID,
) -> bool:
    """Remove a share. Returns True if one existed."""
    removed = await _delete_rows(
        db,
        delete(ResourceGrant).where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.subject_user_id == subject_user_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.resource_id == resource_id,
        ),
    )
    return bool(removed)


async def revoke_for_member(db: AsyncSession, *, organization_id: UUID, user_id: UUID) -> int:
    """Remove every grant made to this person in this organization, of any resource type.

    Grants to a group they belong to are not touched: those go with the group
    membership. Returns how many were removed.
    """
    return await _delete_rows(
        db,
        delete(ResourceGrant).where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.subject_user_id == user_id,
        ),
    )


async def upsert_for_group(
    db: AsyncSession,
    *,
    organization_id: UUID,
    subject_group_id: UUID,
    resource_type: str,
    resource_id: UUID,
    level: GrantLevel,
    created_by_user_id: UUID | None = None,
    discussion: str | None = None,
) -> ResourceGrant:
    """Share a resource with a group, replacing any existing level."""
    result = await db.execute(
        select(ResourceGrant).where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.subject_group_id == subject_group_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.resource_id == resource_id,
        )
    )
    grant = result.scalar_one_or_none()
    if grant is None:
        grant = ResourceGrant(
            organization_id=organization_id,
            subject_group_id=subject_group_id,
            resource_type=resource_type,
            resource_id=resource_id,
            level=level.value,
            created_by_user_id=created_by_user_id,
        )
        db.add(grant)
    else:
        grant.level = level.value
    grant.discussion = discussion
    await db.flush()
    await db.refresh(grant)
    return grant


async def revoke_for_group(
    db: AsyncSession,
    *,
    organization_id: UUID,
    subject_group_id: UUID,
    resource_type: str,
    resource_id: UUID,
) -> bool:
    """Stop sharing with a group. Returns True if a share existed."""
    removed = await _delete_rows(
        db,
        delete(ResourceGrant).where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.subject_group_id == subject_group_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.resource_id == resource_id,
        ),
    )
    return bool(removed)


async def delete_for_resource(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_id: UUID,
) -> int:
    """Drop every grant on a resource.

    Called when the resource itself is deleted: the grant table is generic and
    carries no foreign key to the target, so nothing cascades on its behalf.
    """
    return await _delete_rows(
        db,
        delete(ResourceGrant).where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.resource_id == resource_id,
        ),
    )


async def ids_shared_with_group(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    group_id: UUID,
) -> list[UUID]:
    """The ids of one type's resources shared with one group - a list grouped by department."""
    result = await db.execute(
        select(ResourceGrant.resource_id).where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.subject_group_id == group_id,
        )
    )
    return list(result.scalars().all())


async def list_for_resources(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_ids: list[UUID],
) -> list[ResourceGrant]:
    """All audiences for a batch of same-type resources inside one tenant."""
    if not resource_ids:
        return []
    result = await db.execute(
        select(ResourceGrant).where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.resource_id.in_(resource_ids),
        )
    )
    return list(result.scalars().all())


async def group_grants_for_resources(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_ids: list[UUID],
) -> list[tuple[UUID, UUID]]:
    """(resource id, group id) for every group each resource is shared with, in one query."""
    if not resource_ids:
        return []
    result = await db.execute(
        select(ResourceGrant.resource_id, ResourceGrant.subject_group_id).where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.resource_id.in_(resource_ids),
            ResourceGrant.subject_group_id.is_not(None),
        )
    )
    return [(resource_id, group_id) for resource_id, group_id in result.all() if group_id]


async def count_for_resources(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_type: str,
    resource_ids: list[UUID],
) -> dict[UUID, int]:
    """How many people and groups each resource is explicitly shared with.

    One grouped query for a whole page rather than one per row: a listing that
    wants to say "shared with 3" for twenty secrets would otherwise issue twenty
    counts. Resources with no grants are simply absent from the result.
    """
    if not resource_ids:
        return {}
    result = await db.execute(
        select(ResourceGrant.resource_id, func.count())
        .where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.resource_type == resource_type,
            ResourceGrant.resource_id.in_(resource_ids),
        )
        .group_by(ResourceGrant.resource_id)
    )
    # dict() over the rows rather than `row.count` attribute reads: a column
    # named `count` shadows the Row sequence method as far as a type checker
    # can tell, even though SQLAlchemy resolves it to the value at run time.
    return dict(result.all())


async def lower_edit_data(
    db: AsyncSession,
    *,
    organization_id: UUID,
    resource_id: UUID | None = None,
    owner_user_id: UUID | None = None,
) -> int:
    """Turn `edit_data` grants on pages back into `edit`; how many were changed.

    Name one page (`resource_id`), or a person (`owner_user_id`) for every page of the
    organization they own. The grants are never deleted: the editor keeps what they could
    always do, and only the owner's standing consent to their republishes goes.
    """
    assert (resource_id is None) != (owner_user_id is None)  # one scope, never both or neither
    scope: ColumnElement[bool] = (
        ResourceGrant.resource_id == resource_id
        if resource_id is not None
        else ResourceGrant.resource_id.in_(
            select(Artifact.id).where(
                Artifact.organization_id == organization_id,
                Artifact.owner_user_id == owner_user_id,
            )
        )
    )
    # `execute` is typed to return `Result`; a DML statement returns `CursorResult`,
    # which has the `rowcount` read below.
    result = cast(
        CursorResult[Any],
        await db.execute(
            update(ResourceGrant)
            .where(
                ResourceGrant.organization_id == organization_id,
                ResourceGrant.resource_type == "artifact",
                ResourceGrant.level == GrantLevel.EDIT_DATA.value,
                scope,
            )
            .values(level=GrantLevel.EDIT.value)
        ),
    )
    await db.flush()
    return result.rowcount


async def list_for_group(
    db: AsyncSession, *, organization_id: UUID, group_id: UUID
) -> list[ResourceGrant]:
    """Every grant made to one group - what a department has been given (#2072)."""
    result = await db.execute(
        select(ResourceGrant)
        .where(
            ResourceGrant.organization_id == organization_id,
            ResourceGrant.subject_group_id == group_id,
        )
        .order_by(ResourceGrant.resource_type, ResourceGrant.created_at)
    )
    return list(result.scalars().all())
