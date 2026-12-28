"""Claims and sends a `notification_deliveries` row, one at a time (#1598).

`docs/design/notification-center-plan.md`, Decision 3. Claiming and sending
are two transactions, not one, modelled on `agent_trigger_repo.claim_due` /
`AgentTriggerService.claim_and_advance`'s shape: the claim - which stamps the
lease and increments `attempts` - commits on its own, and only then is each
row sent and settled, each in its own transaction. Holding one session open
across the claim and the send would keep `FOR UPDATE SKIP LOCKED`'s lock alive
during network I/O for no reason, and worse: a process death mid-send would
roll the claim back with it, undoing the very thing that bounds the retry.

`deliver_due_notifications` (`app/worker/tasks/notification_tasks.py`) is the
`deliver-notifications` job; this module holds the logic it calls, tested
directly against a real database.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppException
from app.core.permissions import Perm
from app.db.models.notification import (
    CHAT_NOTIFICATION_CHANNELS,
    NOTIFICATION_OUTER_RETENTION_DAYS,
    NOTIFICATION_READ_RETENTION_DAYS,
    Notification,
    NotificationChannel,
    NotificationEventType,
)
from app.db.models.notification_delivery import DeliveryStatus, NotificationDelivery
from app.db.models.organization import OrganizationMember
from app.db.models.user import User
from app.repositories import member as member_repo
from app.repositories import notification as notification_repo
from app.repositories import outcome as outcome_repo
from app.repositories import user as user_repo
from app.services.authz import PrincipalService
from app.services.channels.notification_send import NotificationRateLimited
from app.services.deployment_settings import DeploymentSettingsService
from app.services.email.service import EmailKey, get_email_service
from app.services.housekeeping.digest_i18n import with_email_phrases
from app.services.notification_catalog import is_mandatory
from app.services.notification_center import (
    APPROVABLE_BY,
    APPROVABLE_CALLS,
    NotificationCenterService,
    absolute_context_url,
)
from app.services.notification_routes import NotificationRouteService
from app.services.notifications import onlooker_approval_calls
from app.services.presence import PresenceService
from app.services.push import PushService
from app.services.routine_notifications import allowed_channels as routine_channels
from app.services.web_push import PushMessage

logger = logging.getLogger(__name__)

# A delivery that has failed this many times is exhausted, not retried again -
# the row settles `failed` and stops being claimed. Five attempts at the
# claim's own backoff (the lease, below) is on the order of ten minutes of
# retrying a transient provider outage before giving up.
MAX_ATTEMPTS = 5

# How long a claim holds a row before another sweep tick may reclaim it -
# comfortably longer than SEND_TIMEOUT, so the original worker's own call has
# already been cancelled by the time a second worker could possibly reclaim.
CLAIM_LEASE = timedelta(minutes=2)

# The lease is not, by itself, a bound on how long `EmailService.send` may run
# - nothing in it or its providers defines one. This is: a hung call is
# cancelled here, well before the lease would let another worker reclaim the
# row, rather than left to hold its claim to the lease's edge.
SEND_TIMEOUT_SECONDS = 30

# What a person in Focus still receives, without a sound: a message somebody
# wrote to them (#3902). Every other push is unchanged by Focus.
QUIET_IN_FOCUS = frozenset({NotificationEventType.MENTIONED})

# The event types with a bespoke template, mapped to it. `approval_requested`
# is chosen dynamically in `_render` instead (Decision 3); every other event
# type without an entry here renders through `EmailKey.NOTIFICATION`, the
# generic fallback off `summary`/`context_url` alone - a bespoke template per
# event type is not scope this plan takes on (Decision 3's own words).
_FIXED_EMAIL_KEY: dict[NotificationEventType, EmailKey] = {
    NotificationEventType.BUDGET_EXCEEDED: EmailKey.BUDGET_EXCEEDED,
    NotificationEventType.USAGE_REPORT: EmailKey.USAGE_REPORT,
    NotificationEventType.AGENT_USAGE_REPORT: EmailKey.USAGE_REPORT,
    NotificationEventType.HOUSEKEEPING_DIGEST: EmailKey.HOUSEKEEPING_DIGEST,
}


def _safe_send_failure(exc: BaseException, *, provider: str = "email provider") -> str:
    """The sentence a failed send may store, for an exception it may not -
    the same rule `app/services/rag/failures.py` applies to a failed ingest.
    An `AppException` is written in this repository, so its message is a
    controlled string; anything else is a foreign `__str__`, and a provider
    SDK's own text routinely carries a host, a bucket or a key in its
    message. `last_error` is read by an app admin reviewing failed
    deliveries (`GET /admin/notifications/deliveries`), not only by whoever
    is already watching the worker log the raw text goes to instead."""
    if isinstance(exc, AppException):
        return str(exc)
    return f"the {provider} failed ({type(exc).__name__}). The worker log has the full error."


class NotificationDeliveryService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self._center = NotificationCenterService(db)
        self._deployment_settings = DeploymentSettingsService(db)

    # -- the claim (transaction 1) ---------------------------------------

    async def claim_and_advance(
        self, *, now: datetime, limit: int = 30
    ) -> list[NotificationDelivery]:
        """Claim due deliveries and stamp their lease, in one committed step.

        `attempts` increments here, at claim time - not later, on a recorded
        outcome. A worker that claims a row and then dies before sending still
        counts that claim against the bound; incrementing on outcome instead
        would let such a row retry forever, since a lost worker never records
        one.
        """
        claimed = await notification_repo.claim_pending_deliveries(
            self.db,
            now=now,
            max_attempts=MAX_ATTEMPTS,
            # The retention sweep's own cutoffs: a delivery whose notification
            # is past its window is not sent on the way to being deleted.
            read_cutoff=now - timedelta(days=NOTIFICATION_READ_RETENTION_DAYS),
            outer_cutoff=now - timedelta(days=NOTIFICATION_OUTER_RETENTION_DAYS),
            limit=limit,
        )
        for delivery in claimed:
            delivery.claimed_at = now
            delivery.claimed_until = now + CLAIM_LEASE
            delivery.attempts += 1
            delivery.retry_safe = False
        await self.db.flush()
        return claimed

    async def reap_exhausted(self, *, now: datetime) -> int:
        """Settle a delivery exhausted on its last claim with no recorded
        outcome - see `notification_repo.reap_exhausted_deliveries`."""
        reaped = await notification_repo.reap_exhausted_deliveries(
            self.db, now=now, max_attempts=MAX_ATTEMPTS
        )
        for delivery_id in reaped:
            logger.warning("notification_delivery_reaped", extra={"delivery_id": str(delivery_id)})
        return len(reaped)

    # -- send and settle (transaction 2, per row) ------------------------

    async def send_and_settle(self, delivery_id: uuid.UUID, *, claimed_at: datetime) -> str:
        """Send one claimed delivery and record what happened.

        Returns one of `"sent"`, `"skipped"`, `"failed"` or `"lost_claim"` -
        the last only when this row's lease lapsed and a second sweep already
        reclaimed it between this worker being handed the row and this call
        opening its own transaction to act on it.
        """
        delivery = await notification_repo.get_delivery(self.db, delivery_id)
        if (
            delivery is None
            or delivery.claimed_at != claimed_at
            or delivery.status != DeliveryStatus.PENDING.value
        ):
            return "lost_claim"

        notification = await notification_repo.get_notification(self.db, delivery.notification_id)
        if notification is None:
            await self._fail(delivery, claimed_at, "notification missing")
            return "failed"

        if notification.outcome_id is not None and await outcome_repo.is_settled(
            self.db, outcome_id=notification.outcome_id
        ):
            # Seen or settled somewhere else while this waited its turn: the push or the
            # mail would only say what the person already knows.
            await self._skip(delivery, claimed_at)
            return "skipped"

        event_type = NotificationEventType(notification.event_type)
        recipient = await user_repo.get_by_id(self.db, notification.recipient_user_id)
        if recipient is None or not recipient.is_active:
            await self._skip(delivery, claimed_at)
            return "skipped"

        push = delivery.channel == NotificationChannel.PUSH.value
        chat = NotificationChannel(delivery.channel) in CHAT_NOTIFICATION_CHANNELS
        if not is_mandatory(event_type):
            allowed = await routine_channels(
                self.db,
                organization_id=notification.organization_id,
                recipient_user_id=recipient.id,
                context=notification.render_context,
            )
            if allowed is not None and NotificationChannel(delivery.channel) not in allowed:
                await self._skip(delivery, claimed_at)
                return "skipped"
            if chat:
                enabled = await self._center.chat_channel_enabled(
                    recipient.id, event_type, NotificationChannel(delivery.channel)
                )
            elif push:
                enabled = await self._center.push_channel_enabled(recipient.id, event_type)
            else:
                enabled = await self._center.email_channel_enabled(recipient.id, event_type)
            if not enabled:
                await self._skip(delivery, claimed_at)
                return "skipped"

        reachable, member = await self._current_member(notification, recipient)
        if not reachable:
            await self._skip(delivery, claimed_at)
            return "skipped"

        # The same recheck the inbox already applies (Decision 7) - a
        # `usage_report` queued while its recipient held `runs:view`, or an
        # ingestion alert queued while they could still see the collection,
        # must not still be mailed once that permission is gone. `reachable`
        # above only proves membership survived, not that the specific
        # content-gate this event type carries still holds. `organization_id`
        # is a placeholder when the notification itself is deployment-wide
        # (`gate_for` never reads it for the branches reachable with a null
        # notification org - `is_app_admin`/`role` alone decide those).
        ctx = PrincipalService(self.db).for_notification_visibility(
            recipient=recipient,
            organization_id=notification.organization_id or uuid.UUID(int=0),
            role=member.role if member else "",
            role_perms=member.role_perms if member else None,
            custom_role_id=member.custom_role_id if member else None,
        )
        gate = await self._center.gate_for(ctx, notification)
        if not gate.visible:
            await self._skip(delivery, claimed_at)
            return "skipped"

        if push:
            return await self._push(delivery, claimed_at, notification)
        if chat:
            try:
                async with asyncio.timeout(SEND_TIMEOUT_SECONDS):
                    outcome = await NotificationRouteService(self.db).deliver(
                        delivery,
                        notification,
                        summary=gate.summary_override or notification.summary,
                        context_url=None if gate.strip_context_url else notification.context_url,
                    )
            except NotificationRateLimited as exc:
                if delivery.attempts >= MAX_ATTEMPTS:
                    await self._fail(delivery, claimed_at, exc.message)
                else:
                    await notification_repo.settle_delivery(
                        self.db,
                        delivery_id=delivery.id,
                        claimed_at=claimed_at,
                        status=DeliveryStatus.PENDING.value,
                        last_error=exc.message,
                        retry_safe=True,
                        retry_at=datetime.now(UTC) + timedelta(seconds=exc.retry_after_seconds),
                    )
                logger.info(
                    "notification_chat_rate_limited",
                    extra={"delivery_id": str(delivery.id), "attempt": delivery.attempts},
                )
                return "failed"
            except Exception as exc:
                logger.exception(
                    "notification_chat_failed", extra={"delivery_id": str(delivery.id)}
                )
                await self._fail(
                    delivery, claimed_at, _safe_send_failure(exc, provider="chat transport")
                )
                return "failed"
            await notification_repo.settle_delivery(
                self.db,
                delivery_id=delivery.id,
                claimed_at=claimed_at,
                status=DeliveryStatus.SENT.value
                if outcome == "sent"
                else DeliveryStatus.SKIPPED.value,
            )
            return outcome

        email_key, context = self._render(
            notification,
            recipient=recipient,
            may_decide=PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE),
            own_call=await self._center.answers_own_call(ctx, notification),
        )
        # Resolved now, not frozen at write time with the rest of
        # `render_context`: `EmailService`'s own contract is that a caller
        # resolves the deployment's *current* name through
        # `DeploymentSettingsService.effective_app_name`, and a send queued
        # before an admin renamed the deployment must not still greet the
        # recipient with the old one by the time it actually goes out.
        context["app_name"] = await self._deployment_settings.effective_app_name()

        try:
            result = await asyncio.wait_for(
                get_email_service().send(key=email_key, to=recipient.email, context=context),
                timeout=SEND_TIMEOUT_SECONDS,
            )
        except TimeoutError:  # pragma: no cover
            # Directly verified - a send that never returns settles exactly
            # this way, checked against the distinct `"send timed out"`
            # `last_error` only this branch (not the generic one below) ever
            # writes. Not a gap in the test, a gap in the tool: the same class
            # of trace loss the write path's savepoint `except` hits, this
            # time across `asyncio.wait_for`'s own cancellation rather than a
            # greenlet switch, and for the same underlying reason - coverage's
            # tracer does not follow this frame across the boundary.
            await self._fail(delivery, claimed_at, "send timed out")
            return "failed"
        except Exception as exc:
            logger.warning(
                "notification_send_failed",
                extra={"delivery_id": str(delivery.id), "error": str(exc)},
            )
            await self._fail(delivery, claimed_at, _safe_send_failure(exc))
            return "failed"

        if not result.accepted:
            logger.warning(
                "notification_send_rejected",
                extra={"delivery_id": str(delivery.id), "error": result.error},
            )
            await self._fail(delivery, claimed_at, "the email provider rejected the message")
            return "failed"

        await notification_repo.settle_delivery(
            self.db,
            delivery_id=delivery.id,
            claimed_at=claimed_at,
            status=DeliveryStatus.SENT.value,
        )
        return "sent"

    async def _quiet(self, notification: Notification) -> bool:
        """Whether this push reaches its recipient in Focus, in the organization
        it is about, and is one Focus quiets."""
        if (
            NotificationEventType(notification.event_type) not in QUIET_IN_FOCUS
            or notification.organization_id is None
        ):
            return False
        return await PresenceService(self.db).in_focus(
            notification.organization_id, notification.recipient_user_id
        )

    async def _push(
        self, delivery: NotificationDelivery, claimed_at: datetime, notification: Notification
    ) -> str:
        """Push a notification to every browser and iPhone its recipient
        subscribed (#2097).

        Sent once any of them took it: retrying would show it again on the ones
        that did. Skipped when there is nobody left to push to - every one
        unsubscribed since it was queued. Retried only when every one still
        there refused it.
        """
        message = PushMessage(
            title=await self._deployment_settings.effective_app_name(),
            body=notification.summary,
            url=notification.context_url or "/dashboard",
            tag=str(notification.id),
            silent=await self._quiet(notification),
        )
        try:
            outcome = await PushService(self.db).send(
                notification.recipient_user_id, message, timeout=SEND_TIMEOUT_SECONDS
            )
        except Exception as exc:
            logger.warning(
                "notification_push_failed",
                extra={"delivery_id": str(delivery.id), "error": str(exc)},
            )
            await self._fail(delivery, claimed_at, _safe_send_failure(exc, provider="push service"))
            return "failed"
        if outcome.sent:
            await notification_repo.settle_delivery(
                self.db,
                delivery_id=delivery.id,
                claimed_at=claimed_at,
                status=DeliveryStatus.SENT.value,
            )
            return "sent"
        if not outcome.failed:
            await self._skip(delivery, claimed_at)
            return "skipped"
        await self._fail(delivery, claimed_at, "every push service refused the message")
        return "failed"

    async def _current_member(
        self, notification: Notification, recipient: User
    ) -> tuple[bool, OrganizationMember | None]:
        """The recipient's current standing, re-checked immediately before
        sending (Decision 3/7): a person no longer reachable is `skipped`, not
        sent to. Returns `(reachable, member)` - `member` is the recipient's
        current membership for an org-scoped notification, or `None` for
        a deployment-wide one (there is no role to have, only `is_app_admin`,
        already checked)."""
        if notification.announcement_id is not None:
            # Always deployment-wide (`organization_id` is a placeholder, per
            # `write()`'s own docstring) but never app-admin-only - the
            # audience is whoever `audience_spec` names, and `gate_for`'s
            # `_announcement_visible` (`notification_center.py`) is the one
            # place that already reads it correctly. Answering `is_app_admin`
            # here instead skipped every ordinary recipient of a targeted or
            # "all" announcement before that check was ever reached.
            return True, None
        if notification.organization_id is None:
            return recipient.is_app_admin, None
        member = await member_repo.get(
            self.db, organization_id=notification.organization_id, user_id=recipient.id
        )
        if member is not None:
            return True, member
        # An app admin holds no membership row anywhere, but `gate_for`'s
        # `ORG_ADMIN_OR_APP_ADMIN` branch already treats one as reachable for
        # an org-scoped row regardless (`notification_center.py`) - an
        # impersonation or user-management `security_event` scoped to another
        # organization is exactly the row `_security_audience` (`notifications.py`)
        # queues an app admin for. `None` here is correct either way:
        # an app admin's standing is `is_app_admin` alone, never a role in an
        # organization they do not belong to.
        return recipient.is_app_admin, None

    def _render(
        self,
        notification: Notification,
        *,
        recipient: User,
        may_decide: bool,
        own_call: bool = False,
    ) -> tuple[EmailKey, dict[str, Any]]:
        """What re-derives at send time is the *gate*, never the whole
        rendering (Decision 3) - `render_context`, frozen at write time, is
        used as written for every event type but one. `approval_requested`
        re-derives which key renders, against the recipient's *current*
        `approvals:decide`, not a snapshot from when the run parked.

        The generic fallback below is the one key built from the *stored*
        column rather than from that frozen context, and so the one place the
        origin is put back on at send time: `context_url` holds a console path,
        and an email has no origin to resolve one against."""
        event_type = NotificationEventType(notification.event_type)
        context = dict(notification.render_context or {})
        if event_type is NotificationEventType.APPROVAL_REQUESTED:
            # Rows stored before the asker line existed have no such key, and a
            # missing one would print as a literal placeholder.
            context.setdefault("asked_by", "")
            context.pop(APPROVABLE_BY, None)
            context.pop(APPROVABLE_CALLS, None)
            decides = recipient.is_app_admin or may_decide or own_call
            if decides:
                return EmailKey.APPROVAL_REQUESTED, context
            # No link at all, and that is the point of it - the same "nothing
            # is asked of this reader, so nothing is offered" `notifications.py`
            # used to build directly; the sweep is what still means it.
            context.pop("approvals_url", None)
            # Nor what the calls would be given, or whose run it is: without
            # `approvals:decide` the queue shows this reader none of that either.
            context.pop("on_behalf_of", None)
            context["calls"] = onlooker_approval_calls(context.get("calls"))
            return EmailKey.APPROVAL_PENDING, context
        # A skipped monthly activation has no failed run or per-run spend to render.
        routine_budget_pause = event_type is NotificationEventType.BUDGET_EXCEEDED and (
            context.get("routine_budget_paused") is True
            or context.get("routine_budget_result") is True
        )
        if event_type is NotificationEventType.HOUSEKEEPING_DIGEST:
            context = with_email_phrases(context)
        fixed = None if routine_budget_pause else _FIXED_EMAIL_KEY.get(event_type)
        if fixed is not None:
            return fixed, context
        return EmailKey.NOTIFICATION, {
            "summary": notification.summary,
            "context_url": absolute_context_url(notification.context_url),
            "app_name": settings.PROJECT_NAME,
        }

    async def _skip(self, delivery: NotificationDelivery, claimed_at: datetime) -> None:
        await notification_repo.settle_delivery(
            self.db,
            delivery_id=delivery.id,
            claimed_at=claimed_at,
            status=DeliveryStatus.SKIPPED.value,
        )

    async def _fail(
        self, delivery: NotificationDelivery, claimed_at: datetime, last_error: str
    ) -> None:
        # Email/push retain their bounded retries. A chat's unknown outcome is
        # terminal: only confirmed non-acceptance above may authorize another
        # claim. Attempts were spent at claim time, before any provider I/O.
        status = (
            DeliveryStatus.FAILED.value
            if delivery.attempts >= MAX_ATTEMPTS
            or NotificationChannel(delivery.channel) in CHAT_NOTIFICATION_CHANNELS
            else DeliveryStatus.PENDING.value
        )
        await notification_repo.settle_delivery(
            self.db,
            delivery_id=delivery.id,
            claimed_at=claimed_at,
            status=status,
            last_error=last_error,
        )

    # -- the failed-deliveries admin view ---------------------------------

    async def list_failed(
        self, *, skip: int, limit: int
    ) -> tuple[list[tuple[NotificationDelivery, Notification]], int]:
        return await notification_repo.list_failed_deliveries(self.db, skip=skip, limit=limit)
