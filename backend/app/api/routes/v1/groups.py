"""Group routes (nested under /orgs/{org_id}/groups).

Shaped like the member routes beside them: the organization is the one in the
path, and `GroupService` decides from the path-org context - the directory requires
`members:view`, `members:manage` may change (including a non-member app admin).
"""

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import (
    GroupQualitySvc,
    GroupSharingSvc,
    GroupSpendSvc,
    GroupSvc,
    PathOrgAuth,
    require_in_path_org,
)
from app.api.public_api import PUBLIC
from app.api.responses import csv_response
from app.core.permissions import Perm
from app.db.models.resource_grant import GrantLevel
from app.schemas.conversation import ChatPerson
from app.schemas.group import (
    GroupCreate,
    GroupLeadUpdate,
    GroupList,
    GroupMemberAdd,
    GroupMemberList,
    GroupMemberRead,
    GroupQualityDetail,
    GroupQualityList,
    GroupRead,
    GroupResourceList,
    GroupShareRequest,
    GroupSpendList,
    GroupUpdate,
    as_group_icon,
)

router = APIRouter(dependencies=[PUBLIC])

_MANAGE = Depends(require_in_path_org(Perm.MEMBERS_MANAGE))
# Who is in which department is the member directory, read as `/members` reads it:
# every built-in role holds `members:view`, a key only when it was issued with it.
_DIRECTORY = Depends(require_in_path_org(Perm.MEMBERS_VIEW))


@router.get("/{org_id}/groups", response_model=GroupList, dependencies=[_DIRECTORY])
async def list_groups(org_id: UUID, service: GroupSvc, ctx: PathOrgAuth) -> Any:
    """Every group in the organization, with its member count. Requires `members:view`."""
    rows = await service.list_groups(ctx)
    people = await service.first_members(ctx, [group.id for group, _ in rows])
    items = [
        GroupRead(
            id=group.id,
            organization_id=group.organization_id,
            name=group.name,
            description=group.description,
            icon=as_group_icon(group.icon),
            monthly_budget_usd=group.monthly_budget_usd,
            monetary_terms=group.monetary_terms or {},
            member_count=count,
            first_members=[ChatPerson.of(user) for user in people.get(group.id, [])],
            created_at=group.created_at,
        )
        for group, count in rows
    ]
    return GroupList(items=items, total=len(items))


@router.get(
    "/{org_id}/groups/spend",
    response_model=GroupSpendList,
    dependencies=[Depends(require_in_path_org(Perm.RUNS_VIEW))],
)
async def group_spend(org_id: UUID, service: GroupSpendSvc, ctx: PathOrgAuth) -> Any:
    """Each department's month to date against its cap. Requires `runs:view`.

    A person in two departments counts in both, so the rows do not sum to the bill.
    """
    return await service.month(ctx)


@router.get(
    "/{org_id}/groups/quality",
    response_model=GroupQualityList,
    dependencies=[Depends(require_in_path_org(Perm.RUNS_VIEW))],
)
async def group_quality(
    org_id: UUID,
    service: GroupQualitySvc,
    ctx: PathOrgAuth,
    from_: date | None = Query(None, alias="from", description="First day, inclusive (UTC)"),
    to: date | None = Query(None, description="Last day, inclusive (UTC)"),
) -> Any:
    """How each department's people rated answers, least helpful first. Requires `runs:view`.

    Defaults to the last 30 days. A rating counts for every department of whoever
    gave it, so the rows are not a partition.
    """
    return await service.overview(ctx, from_date=from_, to_date=to)


@router.get("/{org_id}/groups/{group_id}/quality", response_model=GroupQualityDetail)
async def group_quality_detail(
    org_id: UUID,
    group_id: UUID,
    service: GroupQualitySvc,
    ctx: PathOrgAuth,
    from_: date | None = Query(None, alias="from", description="First day, inclusive (UTC)"),
    to: date | None = Query(None, description="Last day, inclusive (UTC)"),
) -> Any:
    """One department's rating split, its busiest agents and its worst-rated answers.

    `runs:view`, or the department's own lead - decided in the service, since a
    role gate cannot see who leads what.
    """
    return await service.detail(ctx, group_id, from_date=from_, to_date=to)


@router.get("/{org_id}/groups/{group_id}/spend.csv", response_model=None)
async def export_group_spend(
    org_id: UUID, group_id: UUID, service: GroupSpendSvc, ctx: PathOrgAuth
) -> Any:
    """One department's month as CSV, a row per member and agent.

    The runs leave out platform work, whose cost is in the row, so a row can cost
    money and hold no run. Routines and watches are in neither.

    `runs:view`, or the department's own lead - decided in the service, since a
    role gate cannot see who leads what.
    """
    return csv_response(await service.export(ctx, group_id))


@router.post(
    "/{org_id}/groups",
    response_model=GroupRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_MANAGE],
)
async def create_group(org_id: UUID, data: GroupCreate, service: GroupSvc, ctx: PathOrgAuth) -> Any:
    """Create a group. Requires `members:manage`."""
    group = await service.create(ctx, data)
    return GroupRead(
        id=group.id,
        organization_id=group.organization_id,
        name=group.name,
        description=group.description,
        icon=as_group_icon(group.icon),
        monthly_budget_usd=group.monthly_budget_usd,
        monetary_terms=group.monetary_terms or {},
        member_count=0,
        created_at=group.created_at,
    )


@router.patch("/{org_id}/groups/{group_id}", response_model=GroupRead, dependencies=[_MANAGE])
async def update_group(
    org_id: UUID, group_id: UUID, data: GroupUpdate, service: GroupSvc, ctx: PathOrgAuth
) -> Any:
    """Rename a group or change its description. Requires `members:manage`."""
    group, count = await service.update(ctx, group_id, data)
    return GroupRead(
        id=group.id,
        organization_id=group.organization_id,
        name=group.name,
        description=group.description,
        icon=as_group_icon(group.icon),
        monthly_budget_usd=group.monthly_budget_usd,
        monetary_terms=group.monetary_terms or {},
        member_count=count,
        created_at=group.created_at,
    )


@router.delete(
    "/{org_id}/groups/{group_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    dependencies=[_MANAGE],
)
async def delete_group(org_id: UUID, group_id: UUID, service: GroupSvc, ctx: PathOrgAuth) -> None:
    """Delete a group, the grants made to it and the mappings naming it. Requires `members:manage`."""
    await service.delete(ctx, group_id)


@router.get("/{org_id}/groups/{group_id}/resources", response_model=GroupResourceList)
async def list_group_resources(
    org_id: UUID, group_id: UUID, service: GroupSvc, ctx: PathOrgAuth
) -> Any:
    """What a group has been given - agents, knowledge bases, skills, context and apps.

    Narrowed to what the caller may see. Any member may call this.
    """
    items = await service.resources(ctx, group_id)
    return GroupResourceList(items=items, total=len(items))


@router.get("/{org_id}/groups/{group_id}/shareable", response_model=GroupResourceList)
async def list_shareable_with_group(
    org_id: UUID, group_id: UUID, service: GroupSharingSvc, ctx: PathOrgAuth
) -> Any:
    """What the caller could share with this group: what they may edit, not shared yet."""
    items = await service.shareable(ctx, group_id)
    return GroupResourceList(items=items, total=len(items))


@router.post(
    "/{org_id}/groups/{group_id}/shares",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def share_with_group(
    org_id: UUID,
    group_id: UUID,
    data: GroupShareRequest,
    service: GroupSharingSvc,
    ctx: PathOrgAuth,
) -> None:
    """Share several resources with the group at once.

    Each needs the caller to be able to edit it, decided per resource by the
    same rule the Share panel applies - not by a role gate here.
    """
    await service.share(ctx, group_id, data.items, level=GrantLevel(data.level))


@router.get(
    "/{org_id}/groups/{group_id}/members", response_model=GroupMemberList, dependencies=[_DIRECTORY]
)
async def list_group_members(
    org_id: UUID, group_id: UUID, service: GroupSvc, ctx: PathOrgAuth
) -> Any:
    """Who is in one group, and whether the directory or a person put them there. Requires `members:view`."""
    rows = await service.list_members(ctx, group_id)
    items = [
        GroupMemberRead(
            user_id=member.user_id,
            email=email,
            full_name=full_name,
            source=member.source,
            is_lead=member.is_lead,
            created_at=member.created_at,
        )
        for member, email, full_name in rows
    ]
    return GroupMemberList(items=items, total=len(items))


@router.post(
    "/{org_id}/groups/{group_id}/members",
    response_model=GroupMemberRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_group_member(
    org_id: UUID, group_id: UUID, data: GroupMemberAdd, service: GroupSvc, ctx: PathOrgAuth
) -> Any:
    """Put a member of the organization in the group.

    Requires `members:manage`, or leading this group - which the service decides,
    since a role gate here could not see who leads which group.
    """
    member, email, full_name = await service.add_member(org_id, group_id, data.user_id, ctx)
    return GroupMemberRead(
        user_id=member.user_id,
        email=email,
        full_name=full_name,
        source=member.source,
        is_lead=member.is_lead,
        created_at=member.created_at,
    )


@router.delete(
    "/{org_id}/groups/{group_id}/members/{member_user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def remove_group_member(
    org_id: UUID, group_id: UUID, member_user_id: UUID, service: GroupSvc, ctx: PathOrgAuth
) -> None:
    """Take somebody out of the group. Requires `members:manage`, or leading this group."""
    await service.remove_member(org_id, group_id, member_user_id, ctx)


@router.patch(
    "/{org_id}/groups/{group_id}/members/{member_user_id}",
    response_model=GroupMemberRead,
    dependencies=[_MANAGE],
)
async def set_group_lead(
    org_id: UUID,
    group_id: UUID,
    member_user_id: UUID,
    data: GroupLeadUpdate,
    service: GroupSvc,
    ctx: PathOrgAuth,
) -> Any:
    """Make a member the group's lead, or not. Requires `members:manage`."""
    member, email, full_name = await service.set_lead(
        ctx, group_id, member_user_id, is_lead=data.is_lead
    )
    return GroupMemberRead(
        user_id=member.user_id,
        email=email,
        full_name=full_name,
        source=member.source,
        is_lead=member.is_lead,
        created_at=member.created_at,
    )
