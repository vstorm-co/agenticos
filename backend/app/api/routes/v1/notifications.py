"""The notification inbox, and the deployment's own failed-delivery view (#1598).

Every signed-in caller has an inbox, regardless of role - the first four routes
read and write only the caller's own `recipient_user_id`. What each row *shows*
is still gate-checked (`docs/design/notification-center-plan.md`, Decision 7),
inside the service, not at the route layer.

The failed-deliveries view is the other shape entirely: `CurrentAppAdmin`-gated,
deployment-wide, and diagnostic - a permanent send failure is an operational
concern, not a tenant one (Decision 3).
"""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from app.api.deps import (
    Auth,
    CurrentAppAdmin,
    NotificationCenterSvc,
    NotificationDeliverySvc,
    NotificationRouteSvc,
)
from app.db.models.notification import InboxPart
from app.schemas.notification import (
    ClearInboxResult,
    FailedDeliveryList,
    FailedDeliveryRead,
    MarkAllReadResult,
    NotificationList,
    NotificationPreferenceBatchUpdate,
    NotificationPreferenceList,
    NotificationPreferenceRead,
    NotificationPreferenceUpdate,
    NotificationRead,
    UnreadCountRead,
)
from app.schemas.notification_route import NotificationRouteList, NotificationRouteUpdate
from app.services.notification_center import PreferenceItem, decode_cursor, encode_cursor

router = APIRouter()


@router.get("/notifications", response_model=NotificationList)
async def list_notifications(
    service: NotificationCenterSvc,
    ctx: Auth,
    cursor: str | None = Query(None, description="Opaque page token from a previous response"),
    limit: int = Query(50, ge=1, le=100, description="Max items to return"),
    part: InboxPart | None = Query(None, description="Only one part of the Inbox"),
) -> Any:
    """The caller's own inbox, newest first, gate-filtered (Decision 7)."""
    after = decode_cursor(cursor) if cursor else None
    rows, gates, resume = await service.list_inbox(ctx, after=after, limit=limit, part=part)
    items = [
        NotificationRead.from_row(
            row,
            strip_context_url=gates[row.id].strip_context_url,
            summary_override=gates[row.id].summary_override,
            wording_override=gates[row.id].wording_override,
        )
        for row in rows
    ]
    next_cursor = encode_cursor(*resume) if resume is not None else None
    return NotificationList(items=items, next_cursor=next_cursor)


@router.get("/notifications/unread-count", response_model=UnreadCountRead)
async def unread_notification_count(service: NotificationCenterSvc, ctx: Auth) -> Any:
    unread = await service.unread_count(ctx)
    return UnreadCountRead(count=unread.count, approximate=unread.approximate)


@router.get("/notifications/preferences", response_model=NotificationPreferenceList)
async def list_notification_preferences(service: NotificationCenterSvc, ctx: Auth) -> Any:
    """Every `(event_type, channel)` pair the caller may toggle (Decision 4) -
    a mandatory event type or one of the four legacy-column pairs is never
    in this list, because there is no preference to show for it."""
    items = await service.list_preferences(ctx)
    return NotificationPreferenceList(
        items=[
            NotificationPreferenceRead(
                event_type=item.event_type.value, channel=item.channel.value, enabled=item.enabled
            )
            for item in items
        ]
    )


@router.patch("/notifications/preferences", response_model=NotificationPreferenceRead)
async def update_notification_preference(
    data: NotificationPreferenceUpdate, service: NotificationCenterSvc, ctx: Auth
) -> Any:
    """Upsert one pair. 400s a mandatory event type or a legacy-column pair -
    the same refusal `list_notification_preferences` expresses by omission."""
    item: PreferenceItem = await service.update_preference(
        ctx, event_type=data.event_type, channel=data.channel, enabled=data.enabled
    )
    return NotificationPreferenceRead(
        event_type=item.event_type.value, channel=item.channel.value, enabled=item.enabled
    )


@router.put("/notifications/preferences", response_model=NotificationPreferenceList)
async def update_notification_preferences(
    data: NotificationPreferenceBatchUpdate, service: NotificationCenterSvc, ctx: Auth
) -> Any:
    """Replace the given pairs in one transaction - a whole channel at once.

    Refuses the whole request, writing nothing, if any pair cannot be
    switched (a mandatory event type or one of the four legacy e-mail
    pairs) or a pair is repeated. Never changes the `notify_*` e-mail
    settings on the user. Returns every switchable pair, as the `GET` does.
    """
    items = await service.update_preferences(
        ctx,
        [
            PreferenceItem(event_type=i.event_type, channel=i.channel, enabled=i.enabled)
            for i in data.items
        ],
    )
    return NotificationPreferenceList(
        items=[
            NotificationPreferenceRead(
                event_type=item.event_type.value, channel=item.channel.value, enabled=item.enabled
            )
            for item in items
        ]
    )


@router.get("/notifications/destinations", response_model=NotificationRouteList)
async def list_notification_destinations(service: NotificationRouteSvc, ctx: Auth) -> Any:
    """Your routes, up to 100 recent eligible sessions and still-eligible selected ones.

    A linked account alone never enables chat notifications. Groups, unlinked,
    expired and inaccessible accounts are excluded. Console sessions only.
    """
    return await service.list(ctx)


@router.put("/notifications/destinations", response_model=NotificationRouteList)
async def replace_notification_destination(
    data: NotificationRouteUpdate, service: NotificationRouteSvc, ctx: Auth
) -> Any:
    """Choose one private destination per platform in this organization, or null to revoke.

    Replacement revokes pending deliveries to the old grant; they never move to
    the new destination. Personal per-event and per-routine preferences still apply.
    """
    return await service.replace(ctx, data)


@router.patch("/notifications/{notification_id}", response_model=NotificationRead)
async def mark_notification_read(
    notification_id: UUID, service: NotificationCenterSvc, ctx: Auth
) -> Any:
    """Mark one of the caller's own rows read. 404s a row they may not (or may
    no longer) see - the same rule a cross-tenant resource already follows.

    Registered after `PATCH /notifications/preferences`: Starlette matches
    path routes in registration order, and `{notification_id}` would
    otherwise swallow `preferences` as its own path parameter.
    """
    notification, gate = await service.mark_one_read(ctx, notification_id)
    return NotificationRead.from_row(
        notification,
        strip_context_url=gate.strip_context_url,
        summary_override=gate.summary_override,
        wording_override=gate.wording_override,
    )


@router.post("/notifications/mark-all-read", response_model=MarkAllReadResult)
async def mark_all_notifications_read(
    service: NotificationCenterSvc,
    ctx: Auth,
    cursor: str | None = Query(None, description="`next_cursor` from a previous, truncated sweep"),
    part: InboxPart | None = Query(None, description="Only one part of the Inbox"),
) -> Any:
    """Mark the caller's visible unread rows, one bounded window at a time.

    The same opaque cursor the inbox listing uses: a truncated sweep answers
    with where it stopped, and passing that back continues from there rather
    than re-reading the window already covered.
    """
    result = await service.mark_all_read(
        ctx, after=decode_cursor(cursor) if cursor else None, part=part
    )
    return MarkAllReadResult(
        marked=result.marked,
        remaining=result.remaining,
        next_cursor=encode_cursor(*result.resume) if result.resume is not None else None,
    )


@router.delete("/notifications", response_model=ClearInboxResult)
async def clear_notification_inbox(service: NotificationCenterSvc, ctx: Auth) -> Any:
    """Clear everything the caller can currently see, read or not.

    The rows are kept and stop being listed, never deleted: this table is its
    own dedup anchor, so a deleted row is one a retried producer writes again
    (`Notification.dismissed_at`). Capped, and the count says how many were
    actually taken - a backlog past the cap is cleared by asking twice.
    """
    return ClearInboxResult(cleared=await service.clear_inbox(ctx))


@router.delete(
    "/notifications/{notification_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def dismiss_notification(
    notification_id: UUID, service: NotificationCenterSvc, ctx: Auth
) -> Response:
    """Clear one of the caller's own rows. 404s a row they may not - or may no
    longer - see, the same rule `mark_notification_read` follows."""
    await service.dismiss_one(ctx, notification_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/admin/notifications/deliveries", response_model=FailedDeliveryList)
async def list_failed_notification_deliveries(
    service: NotificationDeliverySvc,
    _user: CurrentAppAdmin,
    status: Literal["failed"] = Query(
        "failed", description="Only terminally failed deliveries are listed today"
    ),
    skip: int = Query(0, ge=0, description="Items to skip"),
    limit: int = Query(50, ge=1, le=100, description="Max items to return"),
) -> Any:
    """Deliveries that exhausted their retries, deployment-wide, newest first."""
    rows, total = await service.list_failed(skip=skip, limit=limit)
    items = [FailedDeliveryRead.from_row(delivery, notification) for delivery, notification in rows]
    return FailedDeliveryList(items=items, total=total)
