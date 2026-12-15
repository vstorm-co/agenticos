"""Housekeeping: thresholds, the suggestions they raise, and the answers to them.

Not under `/me/suggestions`, which is the personal onboarding feature: these are
the organization's resources, each finding shown to whoever may act on its
resource. Per-finding and per-resource routes carry no role gate, because the
service decides from the resource's own access rule.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import Auth, HousekeepingSvc, require
from app.api.public_api import ASSISTANT
from app.core.permissions import Perm
from app.schemas.housekeeping import (
    HousekeepingFindingList,
    HousekeepingHistoryList,
    HousekeepingItemRead,
    HousekeepingKeepCreate,
    HousekeepingKeepList,
    HousekeepingKeepRead,
    HousekeepingMemberEstate,
    HousekeepingMuteList,
    HousekeepingPlannedActionList,
    HousekeepingResourceType,
    HousekeepingSettingsRead,
    HousekeepingSettingsUpdate,
    HousekeepingSnoozeCreate,
    HousekeepingSnoozeRead,
    HousekeepingSummary,
    HousekeepingWeeklySeries,
    HousekeepingWindDown,
    HousekeepingWindDownResult,
    PlannedActionResourceType,
    ResourceUsageRead,
    UsageResourceType,
)

router = APIRouter()


@router.get("/settings", response_model=HousekeepingSettingsRead)
async def get_housekeeping_settings(service: HousekeepingSvc, ctx: Auth) -> Any:
    """The organization's thresholds, each type resolved against its default."""
    return await service.settings(ctx)


@router.patch(
    "/settings",
    response_model=HousekeepingSettingsRead,
    dependencies=[Depends(require(Perm.ORG_SETTINGS))],
)
async def update_housekeeping_settings(
    data: HousekeepingSettingsUpdate, service: HousekeepingSvc, ctx: Auth
) -> Any:
    """Change some types' thresholds; the others keep theirs."""
    return await service.update_settings(ctx, data)


@router.get("/findings", response_model=HousekeepingFindingList, dependencies=[ASSISTANT])
async def list_housekeeping_findings(
    service: HousekeepingSvc,
    ctx: Auth,
    resource_type: HousekeepingResourceType | None = Query(None),
    resource_id: UUID | None = Query(None),
    rule: str | None = Query(None, max_length=48),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> Any:
    """Open suggestions the caller may act on, oldest first."""
    return await service.findings(
        ctx,
        resource_type=resource_type,
        resource_id=resource_id,
        rule=rule,
        skip=skip,
        limit=limit,
    )


@router.get("/planned-actions", response_model=HousekeepingPlannedActionList)
async def list_housekeeping_planned_actions(
    service: HousekeepingSvc,
    ctx: Auth,
    resource_type: PlannedActionResourceType | None = Query(None),
) -> Any:
    """Pauses the housekeeping policy announced or made that the caller may act on."""
    return await service.planned_actions(ctx, resource_type=resource_type)


@router.get("/summary", response_model=HousekeepingSummary, dependencies=[ASSISTANT])
async def get_housekeeping_summary(service: HousekeepingSvc, ctx: Auth) -> Any:
    """How many suggestions the caller has to review per resource type, and since when."""
    return await service.summary(ctx)


@router.get("/summary/weekly", response_model=HousekeepingWeeklySeries, dependencies=[ASSISTANT])
async def get_housekeeping_weekly_summary(service: HousekeepingSvc, ctx: Auth) -> Any:
    """How many resources the caller had to review at the end of each of the last eight weeks."""
    return await service.weekly(ctx)


@router.post(
    "/keeps",
    response_model=HousekeepingKeepRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[ASSISTANT],
)
async def record_housekeeping_keep(
    data: HousekeepingKeepCreate, service: HousekeepingSvc, ctx: Auth
) -> Any:
    """Keep a resource for the whole organization; its suggestions close."""
    return await service.record_keep(ctx, data)


@router.get("/keeps", response_model=HousekeepingKeepList)
async def list_housekeeping_keeps(
    service: HousekeepingSvc,
    ctx: Auth,
    resource_type: HousekeepingResourceType | None = Query(None),
) -> Any:
    """The keeps in effect on the resources the caller may act on, of one type or of every type,
    each named and with who decided it, so a list can say which rows are kept and until when."""
    return await service.keeps(ctx, resource_type=resource_type)


@router.get("/history", response_model=HousekeepingHistoryList)
async def list_housekeeping_history(
    service: HousekeepingSvc,
    ctx: Auth,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    own: bool = Query(False),
    actor_user_id: UUID | None = Query(None),
    resource_type: HousekeepingResourceType | None = Query(None),
    resource_id: UUID | None = Query(None),
) -> Any:
    """What was decided and done about housekeeping, newest first: settings changed, keeps
    and their withdrawal, what the policy paused, revoked or called off, and every archive,
    delete, pause or revocation of a resource while it had a suggestion open.

    Whoever holds `org:settings` reads all of it; anyone else reads what they did, and
    what the policy did on its own to a key, routine or knowledge base of theirs. `own`
    asks for that part alone, whoever the caller is. `actor_user_id` keeps what one person
    did, `resource_type` what concerned one type, and `resource_id` with it what concerned
    one resource - a 422 without the type; none widens what the caller reads.
    """
    return await service.history(
        ctx,
        skip=skip,
        limit=limit,
        own=own,
        actor_user_id=actor_user_id,
        resource_type=resource_type,
        resource_id=resource_id,
    )


@router.delete("/keeps/{keep_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
async def revoke_housekeeping_keep(keep_id: UUID, service: HousekeepingSvc, ctx: Auth) -> None:
    """Withdraw a keep; the next nightly pass may suggest the resource again."""
    await service.revoke_keep(ctx, keep_id)


@router.post("/findings/{finding_id}/snooze", response_model=HousekeepingSnoozeRead)
async def snooze_housekeeping_finding(
    finding_id: UUID, data: HousekeepingSnoozeCreate, service: HousekeepingSvc, ctx: Auth
) -> Any:
    """Hide one suggestion from the caller alone for a week or a month."""
    return await service.snooze(ctx, finding_id, data.duration)


@router.delete(
    "/findings/{finding_id}/snooze", status_code=status.HTTP_204_NO_CONTENT, response_model=None
)
async def unsnooze_housekeeping_finding(
    finding_id: UUID, service: HousekeepingSvc, ctx: Auth
) -> None:
    """Show a snoozed suggestion again."""
    await service.unsnooze(ctx, finding_id)


@router.put(
    "/resources/{resource_type}/{resource_id}/mute",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def mute_housekeeping_resource(
    resource_type: HousekeepingResourceType,
    resource_id: UUID,
    service: HousekeepingSvc,
    ctx: Auth,
) -> None:
    """Never remind the caller about a resource again, whatever flags it; others still see it."""
    await service.mute(ctx, resource_type, resource_id)


@router.get("/mutes", response_model=HousekeepingMuteList)
async def list_housekeeping_mutes(
    service: HousekeepingSvc,
    ctx: Auth,
    resource_type: HousekeepingResourceType | None = Query(None),
) -> Any:
    """The caller's own Never choices on one type's resources or on every type, each named, so
    a list can show what they hid and undo it."""
    return await service.mutes(ctx, resource_type=resource_type)


@router.delete(
    "/resources/{resource_type}/{resource_id}/mute",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def unmute_housekeeping_resource(
    resource_type: HousekeepingResourceType,
    resource_id: UUID,
    service: HousekeepingSvc,
    ctx: Auth,
) -> None:
    """Remind the caller about a resource again."""
    await service.unmute(ctx, resource_type, resource_id)


@router.get("/resources/{resource_type}/{resource_id}/usage", response_model=ResourceUsageRead)
async def get_resource_usage(
    resource_type: UsageResourceType,
    resource_id: UUID,
    service: HousekeepingSvc,
    ctx: Auth,
) -> Any:
    """Last use, keep, cost over 30 days and dependants of one resource."""
    return await service.usage(ctx, resource_type, resource_id)


@router.get("/items/{resource_type}/{resource_id}", response_model=HousekeepingItemRead)
async def get_housekeeping_item(
    resource_type: HousekeepingResourceType,
    resource_id: UUID,
    service: HousekeepingSvc,
    ctx: Auth,
) -> Any:
    """Everything the detail panel shows about one resource: its open suggestions, a planned
    action or keep, thirteen weeks of activity, its monthly spend, a timeline and the
    newest history entries.

    Answers 404 for a resource the caller may not act on, as for one that does not exist.
    Amounts are null for a caller who may not see spending.
    """
    return await service.item(ctx, resource_type, resource_id)


@router.get("/members/{membership_id}/estate", response_model=HousekeepingMemberEstate)
async def get_housekeeping_member_estate(
    membership_id: UUID, service: HousekeepingSvc, ctx: Auth
) -> Any:
    """What an inactive member owns in the organization, and which of it somebody else uses.

    Answers 404 unless the caller may manage members, the member is not the caller, and a
    suggestion to review the member is open.
    """
    return await service.member_estate(ctx, membership_id)


@router.post("/members/{membership_id}/wind-down", response_model=HousekeepingWindDownResult)
async def wind_down_housekeeping_member(
    membership_id: UUID, data: HousekeepingWindDown, service: HousekeepingSvc, ctx: Auth
) -> Any:
    """Archive, pause, revoke or hand over an inactive member's items, or undo a wind-down.

    Each item answers done or refused on its own; an item that is not the member's is
    refused, and so is a `transfer` to the member or to anyone else who stopped acting
    here. Answers 404 unless the caller may review the member and the suggestion to
    is open.
    """
    return await service.wind_down(ctx, membership_id, data)


@router.post(
    "/members/{membership_id}/remove",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def remove_housekeeping_member(
    membership_id: UUID, service: HousekeepingSvc, ctx: Auth
) -> Any:
    """Remove a reviewed inactive member from the organization; this cannot be undone.

    Offered only past the organization's removal threshold, which is off by default, and
    never for an Owner, a member the directory or Discord keeps, or a role the caller does
    not outrank. Removal revokes the member's keys, connected apps and account
    connections and stops the routines they created; what they own stays theirs.
    Answers 404 unless the caller may review the member and the suggestion to is open,
    and 400 when removal is not offered for them now.
    """
    await service.remove_member(ctx, membership_id)
