"""Group and GroupMember repository (PostgreSQL async)."""

from collections.abc import Sequence
from decimal import Decimal
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.group import Group, GroupMember
from app.db.models.organization import MembershipSource, OrganizationMember
from app.db.models.user import User


async def create(
    db: AsyncSession,
    *,
    organization_id: UUID,
    name: str,
    description: str | None,
    created_by_user_id: UUID | None,
    icon: str | None = None,
    monthly_budget_usd: Decimal | None = None,
) -> Group:
    group = Group(
        organization_id=organization_id,
        name=name,
        description=description,
        icon=icon,
        monthly_budget_usd=monthly_budget_usd,
        created_by_user_id=created_by_user_id,
    )
    db.add(group)
    await db.flush()
    await db.refresh(group)
    return group


async def get(
    db: AsyncSession, *, organization_id: UUID, group_id: UUID, for_update: bool = False
) -> Group | None:
    """One group, only when it belongs to `organization_id`.

    The organization is part of the lookup rather than checked afterwards, so a
    group id from another tenant reads exactly like one that does not exist.
    `for_update` locks the row, which also holds off a concurrent insert of a
    row referencing it: its foreign-key check takes a lock this one excludes.
    """
    query = select(Group).where(Group.id == group_id, Group.organization_id == organization_id)
    if for_update:
        query = query.with_for_update()
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def get_by_name(db: AsyncSession, *, organization_id: UUID, name: str) -> Group | None:
    result = await db.execute(
        select(Group).where(Group.organization_id == organization_id, Group.name == name)
    )
    return result.scalar_one_or_none()


async def list_for_org(db: AsyncSession, organization_id: UUID) -> list[tuple[Group, int]]:
    """Every group in the organization with how many members it has, by name.

    Unpaged: a group is created by hand, so an organization has tens of them,
    and the sharing picker needs all of them at once.
    """
    members = (
        select(GroupMember.group_id, func.count(GroupMember.id).label("members"))
        .group_by(GroupMember.group_id)
        .subquery()
    )
    result = await db.execute(
        select(Group, func.coalesce(members.c.members, 0))
        .outerjoin(members, members.c.group_id == Group.id)
        .where(Group.organization_id == organization_id)
        .order_by(Group.name, Group.id)
    )
    return [(row[0], int(row[1])) for row in result.all()]


async def first_members(
    db: AsyncSession, *, group_ids: Sequence[UUID], limit: int
) -> dict[UUID, list[User]]:
    """The first few people of each group, leads first and then by when they joined.

    One query for a whole page of groups, for a listing that draws who is in each
    without reading every member of an organization.
    """
    if not group_ids:
        return {}
    ranked = (
        select(
            GroupMember.group_id,
            GroupMember.user_id,
            func.row_number()
            .over(
                partition_by=GroupMember.group_id,
                order_by=(GroupMember.is_lead.desc(), GroupMember.created_at, GroupMember.id),
            )
            .label("place"),
        )
        .where(GroupMember.group_id.in_(group_ids))
        .subquery()
    )
    result = await db.execute(
        select(ranked.c.group_id, User)
        .join(User, User.id == ranked.c.user_id)
        .where(ranked.c.place <= limit)
        .order_by(ranked.c.group_id, ranked.c.place)
    )
    people: dict[UUID, list[User]] = {}
    for group_id, user in result.all():
        people.setdefault(group_id, []).append(user)
    return people


async def get_names(
    db: AsyncSession, *, organization_id: UUID, group_ids: list[UUID]
) -> dict[UUID, str]:
    """Group names by id, for a listing that stores ids and shows names."""
    if not group_ids:
        return {}
    result = await db.execute(
        select(Group.id, Group.name).where(
            Group.organization_id == organization_id, Group.id.in_(group_ids)
        )
    )
    return dict(result.all())


async def update(
    db: AsyncSession,
    group: Group,
    *,
    name: str,
    description: str | None,
    icon: str | None,
    monthly_budget_usd: Decimal | None,
) -> Group:
    group.name = name
    group.description = description
    group.icon = icon
    group.monthly_budget_usd = monthly_budget_usd
    await db.flush()
    await db.refresh(group)
    return group


async def delete_group(db: AsyncSession, group: Group) -> None:
    await db.delete(group)
    await db.flush()


async def lead_ids(db: AsyncSession, group_ids: Sequence[UUID]) -> list[UUID]:
    """Whoever leads any of these groups, once each."""
    result = await db.execute(
        select(GroupMember.user_id)
        .where(GroupMember.group_id.in_(group_ids), GroupMember.is_lead.is_(True))
        .distinct()
    )
    return list(result.scalars().all())


class CappedGroup(NamedTuple):
    """A group with a monthly budget - the column is not null here, by the query."""

    id: UUID
    name: str
    monthly_budget_usd: Decimal


async def member_group_ids(db: AsyncSession, *, organization_id: UUID, user_id: UUID) -> set[UUID]:
    """The organization's groups one person is a member of, in one query."""
    rows = await db.scalars(
        select(Group.id)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(Group.organization_id == organization_id, GroupMember.user_id == user_id)
    )
    return set(rows.all())


async def capped_groups_for_member(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> list[CappedGroup]:
    """The groups one person is in that carry a monthly budget, by name (#2072)."""
    result = await db.execute(
        select(Group.id, Group.name, Group.monthly_budget_usd)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(
            Group.organization_id == organization_id,
            GroupMember.user_id == user_id,
            Group.monthly_budget_usd.is_not(None),
        )
        .order_by(Group.name)
    )
    # The `is not None` only narrows the type; the `WHERE` already did it.
    return [CappedGroup(gid, name, cap) for gid, name, cap in result.all() if cap is not None]


async def count_members(db: AsyncSession, group_id: UUID) -> int:
    result = await db.execute(
        select(func.count(GroupMember.id)).where(GroupMember.group_id == group_id)
    )
    return int(result.scalar_one())


async def list_members(
    db: AsyncSession, group_id: UUID
) -> list[tuple[GroupMember, str, str | None]]:
    """(membership, email, full name) for every member of one group, by address."""
    result = await db.execute(
        select(GroupMember, User.email, User.full_name)
        .join(User, User.id == GroupMember.user_id)
        .where(GroupMember.group_id == group_id)
        .order_by(User.email, GroupMember.id)
    )
    return [(row[0], row[1], row[2]) for row in result.all()]


async def get_member_row(
    db: AsyncSession, *, group_id: UUID, user_id: UUID
) -> tuple[GroupMember, str, str | None] | None:
    """One (membership, email, full name) row, the shape `list_members` returns."""
    result = await db.execute(
        select(GroupMember, User.email, User.full_name)
        .join(User, User.id == GroupMember.user_id)
        .where(GroupMember.group_id == group_id, GroupMember.user_id == user_id)
    )
    row = result.one_or_none()
    return (row[0], row[1], row[2]) if row is not None else None


async def get_member(db: AsyncSession, *, group_id: UUID, user_id: UUID) -> GroupMember | None:
    result = await db.execute(
        select(GroupMember).where(GroupMember.group_id == group_id, GroupMember.user_id == user_id)
    )
    return result.scalar_one_or_none()


async def add_member(
    db: AsyncSession,
    *,
    group_id: UUID,
    user_id: UUID,
    source: MembershipSource,
    added_by_user_id: UUID | None,
) -> GroupMember:
    member = GroupMember(
        group_id=group_id,
        user_id=user_id,
        source=source.value,
        added_by_user_id=added_by_user_id,
    )
    db.add(member)
    await db.flush()
    await db.refresh(member)
    return member


async def set_member_source(
    db: AsyncSession, member: GroupMember, *, source: MembershipSource
) -> GroupMember:
    member.source = source.value
    await db.flush()
    await db.refresh(member)
    return member


async def set_member_lead(db: AsyncSession, member: GroupMember, *, is_lead: bool) -> GroupMember:
    member.is_lead = is_lead
    await db.flush()
    await db.refresh(member)
    return member


async def remove_member(db: AsyncSession, member: GroupMember) -> None:
    await db.delete(member)
    await db.flush()


async def remove_member_from_source(
    db: AsyncSession, member: GroupMember, *, source: MembershipSource
) -> bool:
    """Delete a group membership only if it still came from `source`; returns whether it did.

    The condition is evaluated against the row as it is when the delete runs,
    not as it was read: an administrator taking the membership over in between
    commits `source = manual`, and Postgres re-checks the `WHERE` against that
    version, so the sync's stale read cannot remove a row it no longer owns.

    `synchronize_session="fetch"` because the default evaluates the `WHERE` in
    Python against the loaded object first: on a stale source that marks the
    instance deleted in the session even when the database kept the row.
    """
    result = await db.execute(
        delete(GroupMember)
        .where(GroupMember.id == member.id, GroupMember.source == source.value)
        .returning(GroupMember.id)
        .execution_options(synchronize_session="fetch")
    )
    await db.flush()
    return result.scalar_one_or_none() is not None


async def list_memberships_in_org(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> list[GroupMember]:
    """Every group membership this person holds inside one organization."""
    result = await db.execute(
        select(GroupMember)
        .join(Group, Group.id == GroupMember.group_id)
        .where(Group.organization_id == organization_id, GroupMember.user_id == user_id)
    )
    return list(result.scalars().all())


async def names_for_member(db: AsyncSession, *, organization_id: UUID, user_id: UUID) -> list[str]:
    """The names of the groups this person is in inside one organization, in name order."""
    result = await db.execute(
        select(Group.name)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(Group.organization_id == organization_id, GroupMember.user_id == user_id)
        .order_by(Group.name)
    )
    return list(result.scalars().all())


async def organizations_with_directory_groups(db: AsyncSession, *, user_id: UUID) -> list[UUID]:
    """The organizations in which the directory sync put this person in some group."""
    result = await db.execute(
        select(Group.organization_id)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(
            GroupMember.user_id == user_id,
            GroupMember.source == MembershipSource.DIRECTORY.value,
        )
        .distinct()
    )
    return list(result.scalars().all())


async def delete_memberships_in_org(
    db: AsyncSession, *, organization_id: UUID, user_id: UUID
) -> None:
    """Take a person out of every group in an organization they are leaving.

    The groups belong to the organization and the membership row to the person,
    so neither foreign key cascades when only the membership between them ends.
    """
    in_org = select(Group.id).where(Group.organization_id == organization_id)
    await db.execute(
        delete(GroupMember).where(GroupMember.user_id == user_id, GroupMember.group_id.in_(in_org))
    )
    await db.flush()


async def audience_members(
    db: AsyncSession, *, organization_id: UUID, group_ids: Sequence[UUID]
) -> list[OrganizationMember]:
    """Active organization members in these same-tenant groups, with current roles."""
    if not group_ids:
        return []
    in_groups = (
        select(GroupMember.user_id)
        .join(Group, Group.id == GroupMember.group_id)
        .where(Group.organization_id == organization_id, Group.id.in_(group_ids))
    )
    result = await db.execute(
        select(OrganizationMember)
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.user_id.in_(in_groups),
            User.is_active.is_(True),
        )
    )
    return list(result.unique().scalars().all())
