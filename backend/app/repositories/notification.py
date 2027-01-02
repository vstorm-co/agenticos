"""Notification repository (PostgreSQL async) (#1598)."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import (
    ColumnElement,
    String,
    and_,
    case,
    cast,
    delete,
    func,
    not_,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.announcement import Announcement
from app.db.models.artifact_share_request import ArtifactShareRequest, ShareRequestStatus
from app.db.models.channel_binding_request import BindingRequestStatus, ChannelBindingRequest
from app.db.models.content_report import ContentReport, ReportStatus
from app.db.models.notification import (
    BRIEFING_OCCURRENCE,
    CHAT_NOTIFICATION_CHANNELS,
    ELSEWHERE_EVENT_TYPES,
    WAITING_EVENT_TYPES,
    InboxPart,
    Notification,
    NotificationEventType,
)
from app.db.models.notification_delivery import DeliveryStatus, NotificationDelivery
from app.db.models.notification_preference import NotificationChannelPreference
from app.db.models.user import NotificationPreference, User


async def insert_notification_if_new(db: AsyncSession, notification: Notification) -> bool:
    """Insert `notification`, or do nothing if its dedup key already exists.

    `INSERT ... ON CONFLICT (recipient_user_id, event_type, occurrence_id) DO
    NOTHING` rather than a plain insert relying on the unique constraint to
    raise (Decision 2) - the duplicate case this is built for is expected to
    happen routinely (a retried budget check, a redelivered webhook), so it is
    an ordinary no-op here, not an exception a caller has to catch on every
    retry.
    """
    stmt = (
        pg_insert(Notification)
        .values(
            id=notification.id,
            organization_id=notification.organization_id,
            recipient_user_id=notification.recipient_user_id,
            event_type=notification.event_type,
            occurrence_id=notification.occurrence_id,
            summary=notification.summary,
            context_url=notification.context_url,
            render_context=notification.render_context,
            in_app_visible=notification.in_app_visible,
            announcement_id=notification.announcement_id,
        )
        .on_conflict_do_nothing(index_elements=["recipient_user_id", "event_type", "occurrence_id"])
        .returning(Notification.id)
    )
    result = await db.execute(stmt)
    return result.first() is not None


async def insert_delivery(
    db: AsyncSession, *, notification_id: uuid.UUID, channel: str, route_id: uuid.UUID | None = None
) -> NotificationDelivery:
    delivery = NotificationDelivery(
        id=uuid.uuid4(), notification_id=notification_id, channel=channel, route_id=route_id
    )
    db.add(delivery)
    await db.flush()
    return delivery


async def get_channel_preferences(
    db: AsyncSession, *, user_ids: Sequence[uuid.UUID], event_type: str, channel: str
) -> dict[uuid.UUID, bool]:
    """The stored `(user, event_type, channel)` preference for every id in
    `user_ids`, in one query - a fan-out writing several recipients' rows
    reads every preference it needs once, rather than one at a time. A
    `user_id` absent from the answer means no row yet; Decision 4's
    default-enabled is applied by the caller, not baked in here, so a caller
    that must tell "explicitly off" from "never asked" can.
    """
    if not user_ids:
        return {}
    result = await db.execute(
        select(NotificationChannelPreference.user_id, NotificationChannelPreference.enabled).where(
            NotificationChannelPreference.user_id.in_(user_ids),
            NotificationChannelPreference.event_type == event_type,
            NotificationChannelPreference.channel == channel,
        )
    )
    return dict(result.all())


async def get_legacy_email_preferences(
    db: AsyncSession, *, user_ids: Sequence[uuid.UUID], column: NotificationPreference
) -> dict[uuid.UUID, bool]:
    """One of the three legacy boolean columns on `User`, for every id in
    `user_ids` in one query - still authoritative for the email channel of the
    three agent-lifecycle events they cover (Decision 4). A `user_id` absent
    from the answer means that user row itself is gone."""
    if not user_ids:
        return {}
    result = await db.execute(select(User.id, getattr(User, column)).where(User.id.in_(user_ids)))
    return dict(result.all())


async def list_channel_preferences(
    db: AsyncSession, *, user_id: uuid.UUID
) -> list[NotificationChannelPreference]:
    """Every `(event_type, channel)` this user has explicitly set.

    A pair with no row here has never been touched and defaults to enabled
    (Decision 4) - that default is the caller's to apply, not this query's,
    the same split `get_channel_preference` draws for a single pair.
    """
    result = await db.execute(
        select(NotificationChannelPreference).where(
            NotificationChannelPreference.user_id == user_id
        )
    )
    return list(result.scalars().all())


async def upsert_channel_preference(
    db: AsyncSession, *, user_id: uuid.UUID, event_type: str, channel: str, enabled: bool
) -> NotificationChannelPreference:
    """`INSERT ... ON CONFLICT (user_id, event_type, channel) DO UPDATE` (Decision
    4) - never a plain insert, which would race two concurrent first-time
    `PATCH`es for the same pair into two rows disagreeing on `enabled`.
    `updated_at` is set explicitly: the model's `onupdate` fires only on an
    ORM flush, not on this Core upsert.
    """
    stmt = (
        pg_insert(NotificationChannelPreference)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            event_type=event_type,
            channel=channel,
            enabled=enabled,
        )
        .on_conflict_do_update(
            constraint="uq_notification_preferences_user_event_channel",
            set_={"enabled": enabled, "updated_at": func.now()},
        )
        .returning(NotificationChannelPreference)
    )
    return (await db.execute(stmt)).scalar_one()


async def upsert_channel_preferences(
    db: AsyncSession, *, user_id: uuid.UUID, pairs: list[tuple[str, str, bool]]
) -> None:
    """Upsert many `(event_type, channel, enabled)` pairs in one statement.

    One multi-row `INSERT ... ON CONFLICT DO UPDATE`, so the write is atomic.
    Postgres refuses such a statement when two rows hit the same key, so the
    caller guarantees `pairs` are unique. `updated_at` is set explicitly for
    the same reason as in `upsert_channel_preference`.
    """
    rows = [
        {
            "id": uuid.uuid4(),
            "user_id": user_id,
            "event_type": event_type,
            "channel": channel,
            "enabled": enabled,
        }
        for event_type, channel, enabled in pairs
    ]
    ins = pg_insert(NotificationChannelPreference).values(rows)
    stmt = ins.on_conflict_do_update(
        constraint="uq_notification_preferences_user_event_channel",
        set_={"enabled": ins.excluded.enabled, "updated_at": func.now()},
    )
    await db.execute(stmt)


def _in_part(part: InboxPart) -> ColumnElement[bool]:
    """The rows of one part of the Inbox. What waits and is then settled is dismissed, and
    is listed again as done."""
    waiting = Notification.event_type.in_(sorted(WAITING_EVENT_TYPES))
    briefing = Notification.occurrence_id.startswith(BRIEFING_OCCURRENCE)
    elsewhere = Notification.event_type.in_(sorted(ELSEWHERE_EVENT_TYPES))
    put_away = Notification.dismissed_at.is_not(None)
    read = Notification.read_at.is_not(None)
    news = or_(
        Notification.event_type == NotificationEventType.APPROVAL_REQUESTED.value,
        briefing,
        and_(not_(waiting), not_(elsewhere)),
    )
    if part is InboxPart.WAITING:
        return and_(waiting, not_(put_away))
    if part is InboxPart.NEWS:
        return and_(news, not_(read), not_(put_away))
    if part is InboxPart.DONE:
        return or_(and_(waiting, put_away), and_(news, read))
    # One with an outcome is cleared with it, and until then a call may still go out for it.
    return and_(elsewhere, not_(briefing), not_(put_away), Notification.outcome_id.is_(None))


async def list_inbox_page(
    db: AsyncSession,
    *,
    recipient_id: uuid.UUID,
    organization_id: uuid.UUID,
    is_app_admin: bool = False,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
    part: InboxPart | None = None,
) -> list[Notification]:
    """A page of the inbox, newest first - `id` breaks a `created_at` tie one
    transaction writing several recipients' rows at once can produce.

    `is_app_admin` drops the organization filter entirely rather than
    narrowing it to `organization_id`: an app admin can be a legitimate
    recipient of an org-scoped row (the "admins" audience includes them, with
    no membership of their own in that organization), and
    `get_active_organization` refuses to let them select an organization they
    do not belong to - so without this, that row is gated visible but never
    fetched, since the active-organization filter runs before the gate ever
    sees it.

    `part` narrows it to one part of the Inbox.
    """
    conditions = [
        Notification.recipient_user_id == recipient_id,
        Notification.in_app_visible.is_(True),
        Notification.dismissed_at.is_(None) if part is None else _in_part(part),
    ]
    if not is_app_admin:
        conditions.append(
            or_(
                Notification.organization_id == organization_id,
                Notification.organization_id.is_(None),
            )
        )
    if after is not None:
        after_created_at, after_id = after
        conditions.append(
            or_(
                Notification.created_at < after_created_at,
                and_(Notification.created_at == after_created_at, Notification.id < after_id),
            )
        )
    result = await db.execute(
        select(Notification)
        .where(*conditions)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def list_unread(
    db: AsyncSession,
    *,
    recipient_id: uuid.UUID,
    organization_id: uuid.UUID,
    is_app_admin: bool = False,
    after: tuple[datetime, uuid.UUID] | None = None,
    cap: int,
    part: InboxPart | None = None,
) -> list[Notification]:
    """One batch of candidate unread rows, newest first, up to `cap`.

    The unread badge and mark-all-read both need the gate-aware predicate
    (Decision 7), which cannot be expressed as a plain `COUNT`/`UPDATE` - each
    candidate row is re-checked in the service layer. `cap` bounds one batch of
    that work; `after` is what lets the caller walk past it.

    The cursor matters for the same reason it does in `list_inbox_page`: a
    recipient demoted out of an audience keeps every row addressed to them,
    unread and invisible, sitting *newer* than what they can still see. A
    caller that only ever asked for the first `cap` rows would count and mark
    nothing but those, however many times it asked.

    `is_app_admin` - see `list_inbox_page`'s own note on the same parameter.
    """
    conditions = [
        Notification.recipient_user_id == recipient_id,
        Notification.in_app_visible.is_(True),
        Notification.read_at.is_(None),
        Notification.dismissed_at.is_(None),
    ]
    if part is not None:
        conditions.append(_in_part(part))
    if not is_app_admin:
        conditions.append(
            or_(
                Notification.organization_id == organization_id,
                Notification.organization_id.is_(None),
            )
        )
    if after is not None:
        after_created_at, after_id = after
        conditions.append(
            or_(
                Notification.created_at < after_created_at,
                and_(Notification.created_at == after_created_at, Notification.id < after_id),
            )
        )
    result = await db.execute(
        select(Notification)
        .where(*conditions)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(cap)
    )
    return list(result.scalars().all())


async def get_own(
    db: AsyncSession,
    *,
    notification_id: uuid.UUID,
    recipient_id: uuid.UUID,
    organization_id: uuid.UUID,
    is_app_admin: bool = False,
) -> Notification | None:
    """`is_app_admin` - see `list_inbox_page`'s own note on the same
    parameter: a row `list_inbox` now surfaces to an app admin outside their
    own organizations must be reachable here too, or marking it read 404s."""
    conditions = [
        Notification.id == notification_id,
        Notification.recipient_user_id == recipient_id,
        Notification.in_app_visible.is_(True),
        Notification.dismissed_at.is_(None),
    ]
    if not is_app_admin:
        conditions.append(
            or_(
                Notification.organization_id == organization_id,
                Notification.organization_id.is_(None),
            )
        )
    return await db.scalar(select(Notification).where(*conditions))


async def mark_read(
    db: AsyncSession, notification: Notification, *, read_at: datetime
) -> Notification:
    notification.read_at = read_at
    await db.flush()
    await db.refresh(notification)
    return notification


async def mark_ids_read(db: AsyncSession, *, ids: list[uuid.UUID], read_at: datetime) -> int:
    if not ids:
        return 0
    await db.execute(
        select(Notification.id)
        .where(Notification.id.in_(ids))
        .order_by(Notification.id)
        .with_for_update()
    )
    result = await db.execute(
        update(Notification)
        .where(Notification.id.in_(ids), Notification.read_at.is_(None))
        .values(read_at=read_at)
    )
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def dismiss(
    db: AsyncSession, notification: Notification, *, dismissed_at: datetime
) -> Notification:
    """Clear one row out of its recipient's inbox, keeping the row.

    Not a delete: this table is its own dedup anchor, so the row a producer
    would re-insert is this one - see `Notification.dismissed_at`. Marked read
    at the same moment, because a row nobody will see again cannot go on
    counting towards a badge, and a caller that dismissed an unread row has
    said as much about it as reading it would have.
    """
    notification.dismissed_at = dismissed_at
    if notification.read_at is None:
        notification.read_at = dismissed_at
    await db.flush()
    await db.refresh(notification)
    return notification


async def dismiss_ids(db: AsyncSession, *, ids: list[uuid.UUID], dismissed_at: datetime) -> int:
    """Dismiss several rows at once, skipping any already dismissed.

    The same `ids`-rather-than-a-predicate shape `mark_ids_read` takes, and for
    the same reason: which rows a caller may see is decided by the gate-aware
    check in the service layer (Decision 7), which no single `UPDATE ... WHERE`
    can express.
    """
    if not ids:
        return 0
    await db.execute(
        select(Notification.id)
        .where(Notification.id.in_(ids))
        .order_by(Notification.id)
        .with_for_update()
    )
    result = await db.execute(
        update(Notification)
        .where(Notification.id.in_(ids), Notification.dismissed_at.is_(None))
        .values(
            dismissed_at=dismissed_at,
            read_at=case(
                (Notification.read_at.is_(None), dismissed_at), else_=Notification.read_at
            ),
        )
    )
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def dismiss_occurrence(
    db: AsyncSession, *, event_type: str, occurrence: str, dismissed_at: datetime
) -> int:
    """Close one matter for everybody told of it: what it asked for is settled.

    `occurrence` is the whole occurrence id, or how it starts when it ends in `%`.
    """
    matched = (
        Notification.occurrence_id.startswith(occurrence[:-1], autoescape=True)
        if occurrence.endswith("%")
        else Notification.occurrence_id == occurrence
    )
    ids = await db.scalars(
        select(Notification.id).where(
            Notification.event_type == event_type, matched, Notification.dismissed_at.is_(None)
        )
    )
    return await dismiss_ids(db, ids=list(ids), dismissed_at=dismissed_at)


async def dismiss_settled_requests(
    db: AsyncSession, *, organization_id: uuid.UUID, dismissed_at: datetime
) -> int:
    """Close every request and report of the organization that nobody has to answer any
    more, for everybody told of it: decided, void, or gone with what it was about."""
    still_open = {
        NotificationEventType.ARTIFACT_SHARE_REQUESTED: select(
            cast(ArtifactShareRequest.id, String)
        ).where(
            ArtifactShareRequest.organization_id == organization_id,
            ArtifactShareRequest.status == ShareRequestStatus.PENDING.value,
        ),
        NotificationEventType.CHANNEL_BINDING_REQUESTED: select(
            cast(ChannelBindingRequest.id, String)
        ).where(
            ChannelBindingRequest.organization_id == organization_id,
            ChannelBindingRequest.status == BindingRequestStatus.PENDING.value,
        ),
        NotificationEventType.CONTENT_REPORTED: select(cast(ContentReport.id, String)).where(
            ContentReport.organization_id == organization_id,
            ContentReport.status == ReportStatus.OPEN.value,
        ),
    }
    ids = await db.scalars(
        select(Notification.id).where(
            Notification.organization_id == organization_id,
            Notification.dismissed_at.is_(None),
            or_(
                *(
                    and_(
                        Notification.event_type == event_type.value,
                        Notification.occurrence_id.not_in(open_ids),
                    )
                    for event_type, open_ids in still_open.items()
                )
            ),
        )
    )
    return await dismiss_ids(db, ids=list(ids), dismissed_at=dismissed_at)


async def get_announcements(
    db: AsyncSession, announcement_ids: Sequence[uuid.UUID]
) -> list[Announcement]:
    """Every announcement among `announcement_ids` that still exists, in one
    query - a caller resolving several notifications' announcements in one
    page reads every one it needs at once, rather than one at a time."""
    if not announcement_ids:
        return []
    result = await db.execute(select(Announcement).where(Announcement.id.in_(announcement_ids)))
    return list(result.scalars().all())


async def get_notification(db: AsyncSession, notification_id: uuid.UUID) -> Notification | None:
    """An unscoped lookup - the sweep operates with the platform's own trust,
    not a caller's, so it is not filtered to one recipient the way `get_own` is."""
    return await db.get(Notification, notification_id)


async def get_delivery(db: AsyncSession, delivery_id: uuid.UUID) -> NotificationDelivery | None:
    """Own the bounded send transaction; duplicate claim handoffs cannot both send."""
    result = await db.execute(
        select(NotificationDelivery)
        .where(NotificationDelivery.id == delivery_id)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def claim_pending_deliveries(
    db: AsyncSession,
    *,
    now: datetime,
    max_attempts: int,
    read_cutoff: datetime,
    outer_cutoff: datetime,
    limit: int = 100,
) -> list[NotificationDelivery]:
    """Deliveries due to send, locked so a second sweep tick takes none of them.

    `FOR UPDATE SKIP LOCKED` mirrors `agent_trigger_repo.claim_due` (Decision
    3): two concurrent sweeps take disjoint rows rather than both sending the
    same one. Select-and-lock only - the caller stamps `claimed_at`/
    `claimed_until` and increments `attempts` on the returned rows and flushes
    them under this same lock, the way `AgentTriggerService.claim_and_advance`
    does for a trigger.

    The two cutoffs are `delete_expired`'s own, and are here because nothing
    else orders the two sweeps against each other: a worker recovering after a
    long outage runs both, and whichever goes first decides whether a
    notification past its declared retention window is emailed on the way out.
    A row this sweep may not send is left to the retention sweep rather than
    settled here - it is about to be deleted, and a status nobody will read is
    not worth a write.

    Locked `of=NotificationDelivery`: the join is a predicate on the
    notification, not a row this sweep intends to change, and locking it would
    contend with an inbox read for no reason.
    """
    result = await db.execute(
        select(NotificationDelivery)
        .join(Notification, Notification.id == NotificationDelivery.notification_id)
        .where(
            NotificationDelivery.status == DeliveryStatus.PENDING.value,
            NotificationDelivery.attempts
            < case(
                (
                    NotificationDelivery.channel.in_(list(CHAT_NOTIFICATION_CHANNELS))
                    & NotificationDelivery.retry_safe.is_(False),
                    1,
                ),
                else_=max_attempts,
            ),
            (NotificationDelivery.claimed_until.is_(None))
            | (NotificationDelivery.claimed_until <= now),
            Notification.created_at >= outer_cutoff,
            (Notification.read_at.is_(None)) | (Notification.created_at >= read_cutoff),
        )
        .order_by(NotificationDelivery.created_at.asc())
        .limit(limit)
        .with_for_update(skip_locked=True, of=NotificationDelivery)
    )
    return list(result.scalars().all())


async def settle_delivery(
    db: AsyncSession,
    *,
    delivery_id: uuid.UUID,
    claimed_at: datetime,
    status: str,
    last_error: str | None = None,
    retry_safe: bool = False,
    retry_at: datetime | None = None,
) -> bool:
    """Write a claimed delivery's outcome - but only while still holding the claim.

    Conditioned on `claimed_at` matching the token this worker was issued
    (Decision 3): a worker whose lease lapsed and was reclaimed by a second
    sweep matches zero rows here and its late outcome is discarded, rather
    than overwriting the second worker's.
    """
    if retry_safe and (retry_at is None or status != DeliveryStatus.PENDING.value):
        raise ValueError("A safe notification retry needs a pending state and retry time")
    values: dict[str, object] = {
        "status": status,
        "last_error": last_error,
        "retry_safe": retry_safe,
    }
    if retry_safe:
        # Retire the old handoff token before another claim; a duplicate callback
        # from that attempt must not bypass the provider's requested delay.
        values.update(claimed_at=None, claimed_until=retry_at)
    result = await db.execute(
        update(NotificationDelivery)
        .where(
            NotificationDelivery.id == delivery_id, NotificationDelivery.claimed_at == claimed_at
        )
        .values(**values)
    )
    return bool(result.rowcount)  # ty: ignore[missing-attribute]


async def reap_exhausted_deliveries(
    db: AsyncSession, *, now: datetime, max_attempts: int
) -> list[uuid.UUID]:
    """Deliveries that exhausted their claims with no recorded outcome.

    A worker that dies on a row's *last* allowed claim leaves it `pending`,
    unclaimable (`attempts` already at the bound) and never reaching a
    terminal state - invisible to both the claim query and the
    failed-deliveries view. This settles it `failed` outright, no claim
    needed since the row is already unclaimable, modelled on
    `RunReaperService.reap_stale` (Decision 3).
    """
    result = await db.execute(
        update(NotificationDelivery)
        .where(
            NotificationDelivery.status == DeliveryStatus.PENDING.value,
            NotificationDelivery.attempts
            >= case(
                (
                    NotificationDelivery.channel.in_(list(CHAT_NOTIFICATION_CHANNELS))
                    & NotificationDelivery.retry_safe.is_(False),
                    1,
                ),
                else_=max_attempts,
            ),
            NotificationDelivery.claimed_until < now,
        )
        .values(
            status=DeliveryStatus.FAILED.value,
            retry_safe=False,
            last_error="exhausted without a recorded outcome",
        )
        .returning(NotificationDelivery.id)
    )
    return [row[0] for row in result.all()]


async def delete_expired(db: AsyncSession, *, read_cutoff: datetime, outer_cutoff: datetime) -> int:
    """Drop every row past its retention window (Decision 8), across every tenant.

    Two independent cutoffs, both age-since-*creation* - not since read, so a
    notification opened the day it arrived and one opened the day before its
    outer bound age out the same way: a *read* row past `read_cutoff` is
    dropped regardless of how recently it was read, and *any* row - read or
    not - past `outer_cutoff` is dropped regardless of read state. Deliberately
    unscoped, the same as `sandbox_operation_repo.delete_older_than`: retention
    is the deployment's policy, not a tenant's, and the sweep reads nothing -
    it counts what it deleted. `notification_deliveries` rows cascade with
    their parent (`ON DELETE CASCADE`); `announcements` rows are untouched,
    since nothing here deletes from that table.
    """
    result = await db.execute(
        delete(Notification).where(
            or_(
                and_(Notification.read_at.isnot(None), Notification.created_at < read_cutoff),
                Notification.created_at < outer_cutoff,
            )
        )
    )
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def list_failed_deliveries(
    db: AsyncSession, *, skip: int, limit: int
) -> tuple[list[tuple[NotificationDelivery, Notification]], int]:
    """Terminally failed deliveries, deployment-wide, newest first.

    Joined to `notifications` for the event type and recipient the admin view
    shows - a `NotificationDelivery` row carries neither on its own. The total
    is `count(*) OVER()` on the same statement as the rows, not a second query
    - a window function is evaluated before `LIMIT`/`OFFSET`, so the total is
    the whole match from the same snapshot the page came from - *when* a row
    survives to carry it. `OFFSET` past the last match (`skip` beyond the
    total) discards every row the window function ran on along with it, so an
    empty page falls back to a plain `COUNT`: the one shape that still
    answers "how many" when the page itself has nothing to answer with.
    """
    result = await db.execute(
        select(NotificationDelivery, Notification, func.count().over().label("total"))
        .join(Notification, Notification.id == NotificationDelivery.notification_id)
        .where(NotificationDelivery.status == DeliveryStatus.FAILED.value)
        .order_by(NotificationDelivery.created_at.desc(), NotificationDelivery.id.desc())
        .offset(skip)
        .limit(limit)
    )
    rows = result.all()
    if rows:
        return [(row[0], row[1]) for row in rows], rows[0].total
    total = await db.scalar(
        select(func.count())
        .select_from(NotificationDelivery)
        .where(NotificationDelivery.status == DeliveryStatus.FAILED.value)
    )
    return [], total or 0


async def outcome_ids_for_notifications(
    db: AsyncSession, *, ids: list[uuid.UUID], user_id: uuid.UUID, organization_id: uuid.UUID
) -> list[uuid.UUID]:
    if not ids:
        return []
    rows = await db.scalars(
        select(Notification.outcome_id)
        .where(
            Notification.id.in_(ids),
            Notification.recipient_user_id == user_id,
            Notification.organization_id == organization_id,
            Notification.outcome_id.is_not(None),
        )
        .distinct()
    )
    return [identifier for identifier in rows if identifier is not None]
