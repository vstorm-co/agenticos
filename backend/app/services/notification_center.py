"""The notification write path, and the four inbox reads (#1598).

`docs/design/notification-center-plan.md`, Decisions 2-4 and 7. `write()` turns
a resolved set of recipients into `notifications`/`notification_deliveries`
rows inside the caller's own transaction; the four read methods apply Decision
7's one gate-aware predicate to every row a listing, the unread count and
mark-all-read would otherwise return gate-blind.
"""

import contextlib
import logging
import uuid
from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.models.agent_run import ApprovalStatus
from app.db.models.announcement import Announcement
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.notification import (
    CHAT_NOTIFICATION_CHANNELS,
    Notification,
    NotificationChannel,
    NotificationEventType,
)
from app.db.models.notification_route import NotificationRoute
from app.db.models.user import NotificationPreference
from app.repositories import agent_run as agent_run_repo
from app.repositories import artifact as artifact_repo
from app.repositories import housekeeping as housekeeping_repo
from app.repositories import knowledge_base as knowledge_base_repo
from app.repositories import member as member_repo
from app.repositories import notification as notification_repo
from app.repositories import notification_route as route_repo
from app.repositories import project as project_repo
from app.repositories import virtual_table as virtual_table_repo
from app.repositories import workflow as workflow_repo
from app.schemas.memory import MemoryInboxContext
from app.schemas.notification import CriterionSources
from app.services import rate_limit
from app.services.access import ARTIFACT, PROJECT, TABLE, WORKFLOW, resolve_access
from app.services.authz import (
    Action,
    AuthorizationService,
    NotificationContentTarget,
    PrincipalService,
)
from app.services.collection_access import readable_kb
from app.services.criterion_access import criterion_source_access, readable_criterion_skill_ids
from app.services.memory_access import can_read_shared_memory
from app.services.memory_inbox_policy import InboxWording, inbox_wording
from app.services.notification_catalog import ContentGate, content_gate_for, is_mandatory
from app.services.notification_content_policy import (
    app_admin_visible,
    channels_manage_visible,
    degrade_presentation_for,
    members_manage_visible,
    org_escalation_visible,
    runs_view_visible,
)
from app.services.outcome import OutcomeService
from app.services.push import PushService
from app.services.routine_notifications import allowed_channels as routine_channels

logger = logging.getLogger(__name__)

# The email channel of these four event types is still governed by the three
# legacy boolean columns on `User` (Decision 4) - `usage_report` and
# `agent_usage_report` share one column, since both are the periodic digest the
# column was named for before this feature split it into two event types.
# Public: `notification_delivery.py`'s send-time recheck (Decision 3) reads the
# same authoritative lookup this write-time check does - two copies would be
# two things that could disagree about what "off" means for one event type.
LEGACY_EMAIL_COLUMN: dict[NotificationEventType, NotificationPreference] = {
    NotificationEventType.BUDGET_EXCEEDED: "notify_budget_alerts",
    NotificationEventType.APPROVAL_REQUESTED: "notify_approval_requests",
    NotificationEventType.USAGE_REPORT: "notify_usage_reports",
    NotificationEventType.AGENT_USAGE_REPORT: "notify_usage_reports",
}

_ESCALATION_ROLES = {OrgRoleName.OWNER.value, OrgRoleName.ADMIN.value}


def absolute_context_url(context_url: str | None) -> str:
    """A stored `context_url` as an email must print it - origin and all.

    The column holds a *path* (`/agents/{id}?org={uuid}`) because the console is
    what reads it, and a path is what `next/link` can navigate as a sub-route:
    a destination carrying an origin is somewhere else entirely as far as the
    router is concerned, so the click reloaded the whole document to reach a
    page the reader was usually already standing inside, with the mark-read
    write racing the unload. An email has no origin to resolve a path against,
    which is the whole of why the two shapes differ and why this is the only
    place `FRONTEND_URL` goes back on.

    A value that already carries an origin is returned untouched, on purpose:
    every row written before this column changed meaning holds `FRONTEND_URL`
    plus the path, and no migration rewrites them - a backfill would have to
    know the origin that was current when each row was written. The same branch
    refuses to staple this deployment's origin onto a protocol-relative
    `//somewhere.else`.

    `""` and never `None`, because the generic template prints this straight
    into a button's `href` and `None` there prints the word.
    """
    if not context_url:
        return ""
    if not context_url.startswith("/") or context_url.startswith("//"):
        return context_url
    return f"{settings.FRONTEND_URL.rstrip('/')}{context_url}"


def announcement_audience_roles(role: str | None) -> list[str] | None:
    """Which membership roles an announcement's `role` audience actually means.

    An "admin" audience means the same escalation roles `org_admins` already
    means for `security_event` - an owner outranks an admin, not a role an
    "admin"-only match would silently exclude from their own audience. Read by
    both ends of the send: `AnnouncementService` resolves who the rows are
    written for, `_resolve_announcement_visible` rechecks who may read one, and
    an owner excluded from the first but admitted by the second is an
    announcement nobody can be shown because nobody was ever sent it.
    """
    if role == OrgRoleName.ADMIN.value:
        return list(_ESCALATION_ROLES)
    return [role] if role else None


# Every caller of `write()` names a real organization but three: `ANNOUNCEMENT`
# and `CONFIGURATION_CHANGED` are always deployment-wide (an announcement can
# name several organizations at once, and a deployment setting has no single
# tenant to attribute it to), and `SECURITY_EVENT` is conditionally so - an
# app-admin-audience audit entry (impersonation, an app admin's own user
# management) has no organization either, while one scoped to a tenant's own
# secret or sandbox connection does. Anything else with `organization_id=None`
# is a producer that forgot to pass one, not a legitimate deployment-wide
# event - `write()` catches that rather than letting the row silently reach
# every organization the recipient is a member of (Decision 2's `OR
# organization_id IS NULL` read predicate has no per-event exception).
_DEPLOYMENT_WIDE_ELIGIBLE = frozenset(
    {
        NotificationEventType.SECURITY_EVENT,
        NotificationEventType.CONFIGURATION_CHANGED,
        NotificationEventType.ANNOUNCEMENT,
        NotificationEventType.BACKGROUND_TASK_PAUSED,
    }
)


def _build_togglable_pairs() -> frozenset[tuple[NotificationEventType, NotificationChannel]]:
    """Decision 4's preference surface: every `(event_type, channel)` pair
    this page may show a switch for - every non-mandatory event type's
    in-app channel, and every non-mandatory, non-legacy event type's email
    channel, and every non-mandatory event type's push channel (#2097). Mandatory
    event types (`is_mandatory`) have no preference at all; the four
    `LEGACY_EMAIL_COLUMN` pairs stay `PATCH /users/me`'s."""
    pairs: set[tuple[NotificationEventType, NotificationChannel]] = set()
    for event_type in NotificationEventType:
        if is_mandatory(event_type):
            continue
        pairs.add((event_type, NotificationChannel.IN_APP))
        if event_type is NotificationEventType.MEMORY_DEADLINE_CHANGE:
            continue
        pairs.add((event_type, NotificationChannel.PUSH))
        pairs.update((event_type, channel) for channel in CHAT_NOTIFICATION_CHANNELS)
        if event_type not in LEGACY_EMAIL_COLUMN:
            pairs.add((event_type, NotificationChannel.EMAIL))
    return frozenset(pairs)


# Built once at import time, not per request - the vocabulary is code-defined
# (Decision 1), not read from anywhere a request could change.
_TOGGLABLE_PAIRS = _build_togglable_pairs()


@dataclass(frozen=True)
class _ChannelReads:
    """One fan-out's preferences, by channel, and who can be pushed to.

    A recipient absent from a preference map has no row for it - enabled, as
    every channel is until somebody turns it off.
    """

    in_app: dict[uuid.UUID, bool] = field(default_factory=dict)
    email: dict[uuid.UUID, bool] = field(default_factory=dict)
    push: dict[uuid.UUID, bool] = field(default_factory=dict)
    subscribed: set[uuid.UUID] = field(default_factory=set)
    chat_routes: dict[uuid.UUID, list[NotificationRoute]] = field(default_factory=dict)
    chat_preferences: dict[str, dict[uuid.UUID, bool]] = field(default_factory=dict)


@dataclass(frozen=True)
class UnreadCount:
    """How many unread rows the caller can see, and whether that is all of them.

    `approximate` is true only when the scan stopped on `_UNREAD_SCAN_LIMIT`
    with rows still behind it. Without it, a badge of exactly the cap and a
    genuine count of exactly the cap are the same number.
    """

    count: int
    approximate: bool


@dataclass(frozen=True)
class _UnreadScan:
    """One bounded walk of a recipient's unread rows.

    `visible` is what they can see; `resume` is where the walk stopped, so the
    next one can start there instead of at the newest row again.
    """

    visible: list[uuid.UUID]
    truncated: bool
    resume: tuple[datetime, uuid.UUID] | None


@dataclass(frozen=True)
class MarkAllRead:
    """How many rows one "mark all read" marked, and where to carry on from.

    `marked` is what this request actually changed - rows that were unread when
    its update ran, not rows it merely looked at. Two overlapping sweeps see the
    same visible rows, and the second one changes none of them; reporting what
    it scanned would have it claim work the first had already done.

    `remaining` says the sweep ran out of scan rather than out of inbox, and
    `resume` is what makes asking again finish the job: the next sweep starts
    past the window this one covered. Without it a recipient demoted out of an
    audience - whose whole scan window is rows the read-time gate hides - marked
    nothing, reported `remaining`, and rescanned the identical prefix forever.
    Those rows are never *marked* to force progress: the gate reads current
    permissions, so a restored role would find its security notices already read
    and out of the badge, which is the one thing worse than a sweep that stalls.
    """

    marked: int
    remaining: bool
    resume: tuple[datetime, uuid.UUID] | None = None


@dataclass(frozen=True)
class PreferenceItem:
    """One `(event_type, channel)` pair's current, defaulted-if-unset value."""

    event_type: NotificationEventType
    channel: NotificationChannel
    enabled: bool


# A mandatory event's write budget, keyed on (actor_user_id, event_type) -
# Decision 1's guard against an ordinary write access turning into an
# unmetered fan-out against every admin in an organization. The audit entry
# that names the write still records in full either way; only the
# notification is skipped over the limit.
_MANDATORY_WRITE_LIMIT = rate_limit.Limit(attempts=20, window_seconds=60)

# What goes to the inbox instead, once that budget is spent.
#
# Dropping the event outright is what this used to do, and it defeated the
# guarantee the mandatory event types exist for (#1762): an actor can exhaust
# the shared bucket with twenty benign edits inside a minute and then do the one
# thing an admin is watching for - a secret deleted, an impersonation starting -
# and that event reaches neither the inbox nor email. It is still in the audit
# log, but a mandatory, un-optable-out-of notification exists precisely because
# the audit log is not what admins watch.
#
# So the overflow writes one coalesced row per actor per window instead. Its
# `occurrence_id` is the window, so the second and every later overflow inside
# it are an `ON CONFLICT DO NOTHING` that creates no delivery - which is what
# keeps the fan-out bounded, and is the whole of what the limit was protecting.
#
# It carries no running count. A count would mean rewriting the row on every
# event past the limit, which is the write the limit exists to stop; what the
# reader needs is to know the minute was busier than the inbox can show, and
# where all of it is.
_COALESCED_SUMMARY: dict[NotificationEventType, str] = {
    NotificationEventType.SECURITY_EVENT: (
        "More security events arrived in one minute than this inbox lists "
        "individually. Every one of them is in the audit log."
    ),
    NotificationEventType.CONFIGURATION_CHANGED: (
        "The deployment's settings were changed more times in one minute than "
        "this inbox lists individually. Every change is in the audit log."
    ),
    NotificationEventType.BACKGROUND_TASK_PAUSED: (
        "More kinds of background job were paused in one minute than this inbox "
        "lists individually. Every one is on the Background jobs page."
    ),
}

# One coalesced write per window, claimed before the fan-out rather than
# deduplicated inside it.
#
# `ON CONFLICT DO NOTHING` stops a second row and a second delivery; it does not
# stop the savepoint and the insert attempted for every recipient, and those are
# the work the write budget exists to bound. Without this claim an actor past
# the budget still drives one statement per admin per request, on routes the
# console leaves unmetered - the same amplification with the rows removed.
#
# Keyed on the coalesced occurrence itself, so the Redis key rotates exactly
# with the window the row is written for, and `INCR` is what makes the claim
# atomic across the four workers. It fails open with Redis, like every other
# limit here - but so does the budget above, so an unreachable Redis means
# nothing is ever refused and this path is not reached at all.
_COALESCED_WRITE_CLAIM = rate_limit.Limit(
    attempts=1, window_seconds=_MANDATORY_WRITE_LIMIT.window_seconds
)

# Bounds on the app-side work the gate-aware read paths do, since Decision 7's
# recheck cannot be pushed into a plain `COUNT`/`UPDATE` - each candidate row
# needs its own permission check. Generous enough that an ordinary inbox never
# notices either bound; a pathological backlog is truncated rather than
# unbounded.
_MAX_INBOX_FETCH_ROUNDS = 5
_UNREAD_CANDIDATE_CAP = 500
# How far the badge and mark-all-read will *read* looking for unread rows,
# across as many `_UNREAD_CANDIDATE_CAP` batches as it takes. Both used to make
# exactly one capped fetch and stop, so an account with 600 gate-visible unread
# rows saw a badge of 500 and a "mark all read" that left the hundred oldest
# unread - silently, with nothing in the response saying the request had been
# partial (#1761).
#
# Separate from the cap for the reason `_DISMISS_SCAN_LIMIT` is: the rows the
# gate hides are read and not counted, and they sit newer than the ones that
# are. Bounded rather than exhaustive for the same reason too, and what the
# bound costs is now *said* - `UnreadCount.approximate` and
# `MarkAllRead.remaining` are how a caller tells a truncated answer from an
# exact one, which "exactly 500" never could.
_UNREAD_SCAN_LIMIT = 5_000
# What one "clear" sweeps: how many rows it will *dismiss*, and how many it
# will *read* to find them. Two numbers because they are two different costs,
# and conflating them is what made the first version stall.
#
# Larger than the unread cap because it walks read rows too - clearing an inbox
# is exactly the thing somebody does when it has grown long - and still
# bounded, for the same reason the other two are: each candidate takes its own
# permission check (Decision 7), which no `UPDATE ... WHERE` can express.
_DISMISS_CANDIDATE_CAP = 1000
# How far the scan will read looking for those rows. Separate from the cap
# above because the rows it passes over are not free and are not dismissed: a
# recipient demoted out of an audience keeps every `security_event` ever
# addressed to them, stored and invisible, and those sit *newer* than whatever
# they can still see. The scan has to get past them.
#
# Bounded rather than exhaustive, and this is a deliberate refusal of the
# obvious fix. An unbounded scan makes one `DELETE /notifications` walk however
# large the table has grown, which is a per-request cost the caller does not
# control and the deployment cannot predict. Dismissing the hidden rows instead
# would be worse: `dismissed_at` records that the recipient cleared something,
# and they were never shown it - re-promote them and it is gone.
#
# So: twenty thousand rows read per call, and a backlog of invisible rows
# deeper than that leaves the visible ones behind it unreachable from this
# button. They still age out on the retention sweep, and the honest answer if
# that ever happens to somebody is a narrower query, not a longer walk.
_DISMISS_SCAN_LIMIT = 20_000


def encode_cursor(created_at: datetime, notification_id: uuid.UUID) -> str:
    """The opaque page token `GET /notifications` hands back as `next_cursor`.

    Carries both `created_at` and `id` (Decision 2): `created_at` alone cannot
    break a tie between rows one transaction wrote together for several
    recipients at once.
    """
    return f"{created_at.isoformat()}|{notification_id}"


def decode_cursor(raw: str) -> tuple[datetime, uuid.UUID]:
    try:
        created_at_raw, id_raw = raw.split("|", 1)
        created_at = datetime.fromisoformat(created_at_raw)
        notification_id = uuid.UUID(id_raw)
    except ValueError as exc:
        raise BadRequestError(message="Invalid pagination cursor", details={"cursor": raw}) from exc
    # `fromisoformat` accepts a timestamp with no offset and returns it naive
    # - `encode_cursor` never produces one, since `created_at` comes off a
    # `timestamptz` column, but a client is free to send one by hand.
    # Comparing that against `Notification.created_at` is what asyncpg
    # refuses, as a raw `DataError` rather than the 400 a malformed cursor
    # should be.
    if created_at.tzinfo is None:
        raise BadRequestError(message="Invalid pagination cursor", details={"cursor": raw})
    return created_at, notification_id


def _channel_allowed(
    channels: set[NotificationChannel] | None, channel: NotificationChannel
) -> bool:
    """Whether `write()`'s caller-side restriction permits `channel` at all.

    `None` is every caller but the announcement composer - no restriction
    beyond each recipient's own preference, which `_write_rows`'s batched
    reads still apply either way.
    """
    return channels is None or channel in channels


APPROVABLE_BY = "approvable_by_user_id"
"""`render_context` key of the run's own person's `approval_requested` notice, when the
waiting calls include their own platform call that always asks: they may answer it
without `approvals:decide`, so they are offered the decision like anybody holding it."""

APPROVABLE_CALLS = "approvable_approval_ids"
"""Those calls' approval ids: the offer stands only while one of them still waits."""


def approvable_by(notification: Notification) -> uuid.UUID | None:
    """The run's own person, where the waiting calls include their own platform call."""
    raw = (notification.render_context or {}).get(APPROVABLE_BY)
    return uuid.UUID(raw) if isinstance(raw, str) else None


@dataclass(frozen=True)
class _Gate:
    """One row's outcome under Decision 7's recheck.

    A missing room or project excludes the notification even for administrators.
    After these checks, `approval_requested` reports whether its `context_url`
    (the decide link) should be withheld from a
    reader who no longer holds `approvals:decide`, and what to serve as its
    `summary` instead of the stored one - the row is never rewritten, only
    what is served from it changes (Decision 7). `summary_override` mirrors
    what the email channel already renders for the same reader
    (`notification_delivery.py`'s own `APPROVAL_PENDING` key): the fact that
    a run is held, with no invitation to decide something this reader cannot.
    """

    visible: bool
    strip_context_url: bool = False
    summary_override: str | None = None
    wording_override: dict[str, str] | None = None


@dataclass
class _GateCache:
    """Every `COLLECTIONS_VIEW`/`ANNOUNCEMENT_AUDIENCE` row's dependency in one
    page, resolved once rather than once per row - built by `_build_gate_cache`
    ahead of a batch of `gate_for` calls that would otherwise each query the
    knowledge base or the announcement (and its audience) fresh, even when
    several rows in the same page share one collection or one announcement.
    """

    kb_by_id: dict[uuid.UUID, KnowledgeBase]
    kb_access_by_id: dict[uuid.UUID, bool]
    announcement_visible_by_id: dict[uuid.UUID, bool]
    artifact_visible_by_id: dict[uuid.UUID, bool]
    workflow_visible_by_id: dict[uuid.UUID, bool]
    app_mentions: set[uuid.UUID] = field(default_factory=set)
    project_visible_by_id: dict[uuid.UUID, bool] = field(default_factory=dict)
    conversation_visible_by_id: dict[uuid.UUID, bool] = field(default_factory=dict)
    table_visible_by_id: dict[uuid.UUID, bool] = field(default_factory=dict)
    criterion_visible_by_id: dict[uuid.UUID, bool] = field(default_factory=dict)
    housekeeping_actionable: set[tuple[str, uuid.UUID]] = field(default_factory=set)
    digest_visible_by_id: dict[uuid.UUID, bool] = field(default_factory=dict)
    memory_wording_by_id: dict[uuid.UUID, InboxWording] = field(default_factory=dict)


class NotificationCenterService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # -- write path -----------------------------------------------------

    async def write(
        self,
        *,
        recipients: list[uuid.UUID],
        event_type: NotificationEventType,
        occurrence_id: str,
        summary: str,
        context_url: str | None = None,
        render_context: dict[str, Any] | None = None,
        organization_id: uuid.UUID | None = None,
        announcement_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
        channels: set[NotificationChannel] | None = None,
        use_savepoint: bool = False,
    ) -> list[Notification]:
        """Resolve each recipient's channel preferences and write their rows.

        `use_savepoint=True` is for a caller whose own transaction cannot
        afford to be poisoned by a failure here - `AgentRunnerService.finish`
        is exactly such a context (Decision 2). Nested per recipient, not once
        around the whole fan-out: a failure for one recipient (a deleted
        account, an FK violation) rolls back to that recipient's own
        savepoint and is logged as `notification_write_failed`, but does not
        discard rows already written for the recipients before it - the
        caller's transaction proceeds and commits normally either way.
        Without it, a failure propagates to the caller, which is correct for
        a context built around this write succeeding.

        `channels`, when given, narrows which channels this occurrence may
        ever use - the announcement composer's own "pick channels" (Decision
        5). It only ever narrows: a recipient who has turned a channel off
        stays off regardless of what the sender picked, the same as every
        other event type. `None` (every other caller) means no restriction
        beyond each recipient's own preference, unchanged from before this
        parameter existed.

        Raises:
            AssertionError: `organization_id` is `None` for an event type that
                is not deployment-wide-eligible - a producer that forgot to
                scope its write, not a caller this method can guess a tenant
                for.
        """
        if organization_id is None and event_type not in _DEPLOYMENT_WIDE_ELIGIBLE:
            raise AssertionError(f"{event_type.value} requires an organization_id")
        mandatory = is_mandatory(event_type)
        if mandatory:
            # `actor_user_id` is usually who to key the budget on, but a
            # system-triggered audit entry (no human actor) has none - and
            # skipping the limiter for that case, rather than bounding it too,
            # is exactly the unmetered-fan-out this guard exists to prevent.
            # `"system"` is not a valid UUID, so it can never collide with a
            # real actor's own bucket.
            decision = await rate_limit.consume(
                surface="notification_mandatory_write",
                caller=f"user:{actor_user_id or 'system'}:{event_type.value}",
                limit=_MANDATORY_WRITE_LIMIT,
            )
            if not decision.allowed:
                logger.warning(
                    "notification_write_rate_limited",
                    extra={"event_type": event_type.value, "actor_user_id": str(actor_user_id)},
                )
                return await self._write_coalesced(
                    recipients=recipients,
                    event_type=event_type,
                    actor_user_id=actor_user_id,
                    context_url=context_url,
                    render_context=render_context,
                    organization_id=organization_id,
                    channels=channels,
                    use_savepoint=use_savepoint,
                )

        kwargs: dict[str, Any] = {
            "recipients": recipients,
            "event_type": event_type,
            "occurrence_id": occurrence_id,
            "summary": summary,
            "context_url": context_url,
            "render_context": render_context,
            "organization_id": organization_id,
            "announcement_id": announcement_id,
            "mandatory": mandatory,
            "channels": channels,
            "use_savepoint": use_savepoint,
        }
        return await self._write_rows(**kwargs)

    async def _write_coalesced(
        self,
        *,
        recipients: list[uuid.UUID],
        event_type: NotificationEventType,
        actor_user_id: uuid.UUID | None,
        context_url: str | None,
        render_context: dict[str, Any] | None,
        organization_id: uuid.UUID | None,
        channels: set[NotificationChannel] | None,
        use_savepoint: bool,
    ) -> list[Notification]:
        """One row saying the minute was busier than the inbox can list.

        Written in place of an event the mandatory-write budget refused, so
        that a mandatory event type keeps the guarantee it exists for: the
        inbox says *something* happened even when it cannot say each thing.
        `_COALESCED_SUMMARY` above has the whole reasoning, including why there
        is no count.

        The window is a wall-clock bucket of the limit's own length rather than
        the limiter's window, which starts at whenever its first attempt landed
        and is not readable from here. The two are the same length and can be
        offset from each other, so a burst straddling a boundary writes two
        coalesced rows rather than one - which is a row too many, not an event
        too few, and is the direction to err in.

        The event type, the audience, the organization and the link are the
        refused write's own: this is the same event, said less precisely, and a
        row that reached a different audience or a different tenant would be a
        second defect rather than a fix for this one.

        The tenant is in the occurrence id for the same reason. Dedup is
        `(recipient, event_type, occurrence_id)`, so one actor overflowing in two
        organizations inside one minute would otherwise give somebody who
        administers both only the first organization's notice - the second row a
        no-op, carrying a different tenant and a different link nobody ever sees.

        The write is claimed once per window before the fan-out starts, never
        left to the conflict clause: see `_COALESCED_WRITE_CLAIM`.
        """
        window = int(datetime.now(UTC).timestamp()) // _MANDATORY_WRITE_LIMIT.window_seconds
        scope = organization_id or "deployment"
        occurrence_id = f"coalesced:{scope}:{actor_user_id or 'system'}:{window}"
        claim = await rate_limit.consume(
            surface="notification_coalesced_write",
            caller=f"{event_type.value}:{occurrence_id}",
            limit=_COALESCED_WRITE_CLAIM,
        )
        if not claim.allowed:
            return []
        return await self._write_rows(
            recipients=recipients,
            event_type=event_type,
            occurrence_id=occurrence_id,
            summary=_COALESCED_SUMMARY[event_type],
            context_url=context_url,
            render_context={
                **(render_context or {}),
                "wording": "coalesced",
                "coalesced": event_type.value,
            },
            organization_id=organization_id,
            announcement_id=None,
            mandatory=True,
            channels=channels,
            use_savepoint=use_savepoint,
        )

    async def _write_rows(
        self,
        *,
        recipients: list[uuid.UUID],
        event_type: NotificationEventType,
        occurrence_id: str,
        summary: str,
        context_url: str | None,
        render_context: dict[str, Any] | None,
        organization_id: uuid.UUID | None,
        announcement_id: uuid.UUID | None,
        mandatory: bool,
        channels: set[NotificationChannel] | None,
        use_savepoint: bool,
    ) -> list[Notification]:
        """Preference reads batch across the whole fan-out - one query per
        channel rather than one per recipient (a mandatory event's rows read
        no preference, since they are visible/delivered regardless - only who
        has a browser to push to). The
        insert side stays per recipient: `insert_notification_if_new`'s
        dedup-on-conflict is what makes one bad recipient's FK violation, under
        `use_savepoint`, discard only its own row rather than every recipient
        ahead of it - a bulk insert would need to give that up.
        """
        channels_read = _ChannelReads()
        if not use_savepoint:
            channels_read = await self._read_channels(
                recipients=recipients,
                event_type=event_type,
                mandatory=mandatory,
                organization_id=organization_id,
            )
        else:
            # Inside a savepoint of its own, for the same reason the
            # inserts below have theirs. A failed statement - a timeout,
            # a cancellation - aborts the whole PostgreSQL transaction,
            # not just itself, so a preference read that raised outside
            # any savepoint would leave the caller unable to commit the
            # terminal run update this contract exists to protect
            # (Decision 2). Nothing is assumed about the preferences
            # that were not read: the write is abandoned rather than
            # sent to somebody who may have turned the channel off.
            try:
                async with self.db.begin_nested():
                    channels_read = await self._read_channels(
                        recipients=recipients,
                        event_type=event_type,
                        mandatory=mandatory,
                        organization_id=organization_id,
                    )
            except Exception:
                logger.exception(
                    "notification_preferences_failed",
                    extra={
                        "event_type": event_type.value,
                        "occurrence_id": occurrence_id,
                    },
                )
                # A mandatory event is written whatever anyone's preferences
                # say, so a failed read costs it only the push - who could be
                # pushed to was the one thing it asked.
                if not mandatory:
                    return []

        written: list[Notification] = []
        for recipient_id in recipients:
            recipient_channels = channels
            if not mandatory and render_context and "routine_origin_id" in render_context:
                try:
                    async with self.db.begin_nested() if use_savepoint else nullcontext():
                        current = await routine_channels(
                            self.db,
                            organization_id=organization_id,
                            recipient_user_id=recipient_id,
                            context=render_context,
                        )
                except SQLAlchemyError:
                    if not use_savepoint:
                        raise
                    logger.exception(
                        "routine_notification_policy_failed",
                        extra={"event_type": event_type.value, "occurrence_id": occurrence_id},
                    )
                    continue
                if current is not None:
                    recipient_channels = current if channels is None else current & channels
            # A recipient absent from either map means the same as a `None`
            # read did before batching: no preference row yet (or, for the
            # legacy column, a user row already gone) - default enabled.
            # `channels`, when given, narrows on top of that preference
            # rather than replacing it - a recipient who has turned a
            # channel off stays off regardless of what the sender picked.
            in_app_visible = mandatory or (
                _channel_allowed(recipient_channels, NotificationChannel.IN_APP)
                and channels_read.in_app.get(recipient_id, True)
            )
            email_enabled = mandatory or (
                _channel_allowed(recipient_channels, NotificationChannel.EMAIL)
                and channels_read.email.get(recipient_id, True)
            )
            # Only for somebody with a browser to push to: a delivery row for
            # nobody would sit in the sweep's queue to be skipped.
            push_enabled = recipient_id in channels_read.subscribed and (
                mandatory
                or (
                    _channel_allowed(recipient_channels, NotificationChannel.PUSH)
                    and channels_read.push.get(recipient_id, True)
                )
            )
            chat_routes = [
                route
                for route in channels_read.chat_routes.get(recipient_id, [])
                if mandatory
                or (
                    _channel_allowed(recipient_channels, NotificationChannel(route.channel))
                    and channels_read.chat_preferences.get(route.channel, {}).get(
                        recipient_id, True
                    )
                )
            ]
            if not use_savepoint:
                notification = await self._write_one(
                    recipient_id=recipient_id,
                    event_type=event_type,
                    occurrence_id=occurrence_id,
                    summary=summary,
                    context_url=context_url,
                    render_context=render_context,
                    organization_id=organization_id,
                    announcement_id=announcement_id,
                    in_app_visible=in_app_visible,
                    email_enabled=email_enabled,
                    push_enabled=push_enabled,
                    chat_routes=chat_routes,
                )
                if notification is not None:
                    written.append(notification)
                continue
            # Nested per recipient, not once around the whole fan-out: one
            # recipient a write here cannot reach (a deleted account, an FK
            # violation) must not discard every row already written for the
            # recipients before them in this same call (Decision 2's
            # best-effort contract is "this write never breaks the caller",
            # not "one bad recipient breaks everyone else's notification").
            try:
                async with self.db.begin_nested():
                    notification = await self._write_one(
                        recipient_id=recipient_id,
                        event_type=event_type,
                        occurrence_id=occurrence_id,
                        summary=summary,
                        context_url=context_url,
                        render_context=render_context,
                        organization_id=organization_id,
                        announcement_id=announcement_id,
                        in_app_visible=in_app_visible,
                        email_enabled=email_enabled,
                        push_enabled=push_enabled,
                        chat_routes=chat_routes,
                    )
            except Exception:  # pragma: no cover
                # Directly verified (a forced FK violation logs exactly this
                # and continues to the next recipient, checked with a spy on
                # `logger.exception`) - not a gap in the test, a gap in the
                # tool. `coverage.py`'s tracer loses this frame across the
                # greenlet boundary SQLAlchemy's asyncpg bridge switches
                # through to unwind an exception raised inside
                # `begin_nested()`, the same class of trace loss the
                # successful path does not hit, since nothing there crosses a
                # greenlet switch while unwinding.
                logger.exception(
                    "notification_write_failed",
                    extra={
                        "event_type": event_type.value,
                        "occurrence_id": occurrence_id,
                        "recipient_id": str(recipient_id),
                    },
                )
                continue
            if notification is not None:
                written.append(notification)
        return written

    async def _read_channels(
        self,
        *,
        recipients: list[uuid.UUID],
        event_type: NotificationEventType,
        mandatory: bool,
        organization_id: uuid.UUID | None = None,
    ) -> _ChannelReads:
        """Every channel's preference for the whole fan-out, one query each, and
        who has a browser or an iPhone to push to. A mandatory event reads no
        preference - it reaches every channel - but still only pushes to a
        subscriber."""
        subscribed = await PushService(self.db).subscribed(recipients)
        chat_routes: dict[uuid.UUID, list[NotificationRoute]] = {}
        chat_preferences: dict[str, dict[uuid.UUID, bool]] = {}
        if organization_id is not None:
            for route in await route_repo.routes(
                self.db, organization_id=organization_id, user_ids=recipients
            ):
                chat_routes.setdefault(route.user_id, []).append(route)
            if not mandatory:
                for channel in {
                    route.channel for routes in chat_routes.values() for route in routes
                }:
                    chat_preferences[channel] = await notification_repo.get_channel_preferences(
                        self.db, user_ids=recipients, event_type=event_type.value, channel=channel
                    )
        if mandatory:
            return _ChannelReads(subscribed=subscribed, chat_routes=chat_routes)
        in_app_by_recipient = await notification_repo.get_channel_preferences(
            self.db,
            user_ids=recipients,
            event_type=event_type.value,
            channel=NotificationChannel.IN_APP.value,
        )
        legacy_column = LEGACY_EMAIL_COLUMN.get(event_type)
        # Exactly one authoritative lookup per event type (Decision 4): the
        # legacy column for the three events it already governs, the
        # preference table for every other event type - the two vocabularies
        # never overlap.
        email_by_recipient = (
            await notification_repo.get_legacy_email_preferences(
                self.db, user_ids=recipients, column=legacy_column
            )
            if legacy_column is not None
            else await notification_repo.get_channel_preferences(
                self.db,
                user_ids=recipients,
                event_type=event_type.value,
                channel=NotificationChannel.EMAIL.value,
            )
        )
        push_by_recipient = await notification_repo.get_channel_preferences(
            self.db,
            user_ids=recipients,
            event_type=event_type.value,
            channel=NotificationChannel.PUSH.value,
        )
        return _ChannelReads(
            in_app=in_app_by_recipient,
            email=email_by_recipient,
            push=push_by_recipient,
            subscribed=subscribed,
            chat_routes=chat_routes,
            chat_preferences=chat_preferences,
        )

    async def _write_one(
        self,
        *,
        recipient_id: uuid.UUID,
        event_type: NotificationEventType,
        occurrence_id: str,
        summary: str,
        context_url: str | None,
        render_context: dict[str, Any] | None,
        organization_id: uuid.UUID | None,
        announcement_id: uuid.UUID | None,
        in_app_visible: bool,
        email_enabled: bool,
        push_enabled: bool,
        chat_routes: list[NotificationRoute] | None = None,
    ) -> Notification | None:
        notification = Notification(
            id=uuid.uuid4(),
            organization_id=organization_id,
            recipient_user_id=recipient_id,
            event_type=event_type.value,
            occurrence_id=occurrence_id,
            summary=summary,
            context_url=context_url,
            render_context=render_context,
            in_app_visible=in_app_visible,
            announcement_id=announcement_id,
        )
        inserted = await notification_repo.insert_notification_if_new(self.db, notification)
        if not inserted:
            return None
        # The shared state (#2575): a muted cause arrives already cleared, with nothing
        # queued to e-mail or push.
        outcome = await OutcomeService(self.db).attach(notification)
        if outcome is not None and outcome.status != "open":
            return notification

        if email_enabled:
            await notification_repo.insert_delivery(
                self.db,
                notification_id=notification.id,
                channel=NotificationChannel.EMAIL.value,
            )
        if push_enabled:
            await notification_repo.insert_delivery(
                self.db,
                notification_id=notification.id,
                channel=NotificationChannel.PUSH.value,
            )
        for route in chat_routes or []:
            await notification_repo.insert_delivery(
                self.db, notification_id=notification.id, channel=route.channel, route_id=route.id
            )
        return notification

    async def _channel_enabled(
        self, user_id: uuid.UUID, event_type: NotificationEventType, channel: NotificationChannel
    ) -> bool:
        prefs = await notification_repo.get_channel_preferences(
            self.db, user_ids=[user_id], event_type=event_type.value, channel=channel.value
        )
        return prefs.get(user_id, True)

    async def push_channel_enabled(
        self, user_id: uuid.UUID, event_type: NotificationEventType
    ) -> bool:
        """The send-time recheck for a push delivery (Decision 3): the
        preference table, as for every channel but the four legacy email pairs."""
        return await self._channel_enabled(user_id, event_type, NotificationChannel.PUSH)

    async def chat_channel_enabled(
        self, user_id: uuid.UUID, event_type: NotificationEventType, channel: NotificationChannel
    ) -> bool:
        if channel not in CHAT_NOTIFICATION_CHANNELS:
            raise ValueError("Not a chat notification channel")
        return await self._channel_enabled(user_id, event_type, channel)

    async def email_channel_enabled(
        self, user_id: uuid.UUID, event_type: NotificationEventType
    ) -> bool:
        """Exactly one authoritative lookup per event type (Decision 4): the
        legacy column for the four events it already governs, the preference
        table for every other event type - the two vocabularies never overlap.

        Public: also the send-time recheck `notification_delivery.py` performs
        immediately before calling the email provider (Decision 3), so a
        preference switched off during a provider outage is honoured by the
        retry that finally succeeds rather than by the write alone. `write()`'s
        own fan-out does not call this - it reads the same two repository
        functions in bulk across every recipient before its loop starts
        (`_write_rows`), and this is the one-row shape of the same lookup for
        a caller checking a single recipient on its own.
        """
        legacy_column = LEGACY_EMAIL_COLUMN.get(event_type)
        if legacy_column is not None:
            prefs = await notification_repo.get_legacy_email_preferences(
                self.db, user_ids=[user_id], column=legacy_column
            )
            return prefs.get(user_id, True)
        return await self._channel_enabled(user_id, event_type, NotificationChannel.EMAIL)

    # -- reads, all gate-aware (Decision 7) ------------------------------

    async def list_inbox(
        self, ctx: AuthContext, *, after: tuple[datetime, uuid.UUID] | None, limit: int
    ) -> tuple[list[Notification], dict[uuid.UUID, _Gate], tuple[datetime, uuid.UUID] | None]:
        """A page of the inbox. Returns the visible rows, each one's `_Gate` -
        what to withhold or override when serializing it - and a resume
        cursor. The cursor is `None` only once the underlying scan is
        genuinely exhausted (an empty or short batch), never merely because
        `_MAX_INBOX_FETCH_ROUNDS` cut a gate-heavy scan short - a caller that
        instead inferred "no more" from `len(rows) < limit` would drop every
        row past the round cap rather than page to it.
        """
        user_id = self._require_caller(ctx)
        visible: list[Notification] = []
        gates: dict[uuid.UUID, _Gate] = {}
        cursor = after
        for _ in range(_MAX_INBOX_FETCH_ROUNDS):
            batch = await notification_repo.list_inbox_page(
                self.db,
                recipient_id=user_id,
                organization_id=ctx.organization_id,
                is_app_admin=ctx.is_app_admin,
                after=cursor,
                limit=limit,
            )
            if not batch:
                return visible, gates, None
            cache = await self._build_gate_cache(ctx, batch)
            for row in batch:
                gate = await self.gate_for(ctx, row, cache)
                if gate.visible:
                    visible.append(row)
                    gates[row.id] = gate
                    if len(visible) == limit:
                        return visible, gates, (row.created_at, row.id)
            cursor = (batch[-1].created_at, batch[-1].id)
            if len(batch) < limit:
                return visible, gates, None
        return visible, gates, cursor

    async def _unread_scan(
        self,
        ctx: AuthContext,
        user_id: uuid.UUID,
        *,
        after: tuple[datetime, uuid.UUID] | None = None,
    ) -> _UnreadScan:
        """One bounded walk of the caller's unread rows, starting after `after`.

        Walks the cursor for the reason `clear_inbox` does: one capped fetch
        starting at the newest row is the same page every time, so a recipient
        whose newest rows all fail the read-time gate would count nothing and
        mark nothing however often they asked. Bounded by `_UNREAD_SCAN_LIMIT`,
        and `truncated` is what the bound costs.

        `resume` is where it stopped, so a caller holding a truncated answer can
        continue past this window rather than re-reading it.
        """
        visible: list[uuid.UUID] = []
        scanned = 0
        cursor = after
        while scanned < _UNREAD_SCAN_LIMIT:
            batch = await notification_repo.list_unread(
                self.db,
                recipient_id=user_id,
                organization_id=ctx.organization_id,
                is_app_admin=ctx.is_app_admin,
                after=cursor,
                cap=_UNREAD_CANDIDATE_CAP,
            )
            if not batch:
                return _UnreadScan(visible=visible, truncated=False, resume=None)
            scanned += len(batch)
            cache = await self._build_gate_cache(ctx, batch)
            for row in batch:
                gate = await self.gate_for(ctx, row, cache)
                if gate.visible:
                    visible.append(row.id)
            if len(batch) < _UNREAD_CANDIDATE_CAP:
                return _UnreadScan(visible=visible, truncated=False, resume=None)
            cursor = (batch[-1].created_at, batch[-1].id)
        # Out of scan. Whether that is also out of inbox takes one more row to
        # answer, and it is worth the query: an inbox holding exactly the scan
        # limit ends on a full batch, and calling that truncated would put back
        # the exact-boundary ambiguity these two flags exist to remove.
        beyond = await notification_repo.list_unread(
            self.db,
            recipient_id=user_id,
            organization_id=ctx.organization_id,
            is_app_admin=ctx.is_app_admin,
            after=cursor,
            cap=1,
        )
        return _UnreadScan(visible=visible, truncated=bool(beyond), resume=cursor)

    async def unread_count(self, ctx: AuthContext) -> UnreadCount:
        user_id = self._require_caller(ctx)
        scan = await self._unread_scan(ctx, user_id)
        return UnreadCount(count=len(scan.visible), approximate=scan.truncated)

    async def mark_one_read(
        self, ctx: AuthContext, notification_id: uuid.UUID
    ) -> tuple[Notification, _Gate]:
        """Returns the row and its `_Gate` - the same pair `list_inbox` returns
        per row, for whichever reader marked it."""
        user_id = self._require_caller(ctx)
        notification = await notification_repo.get_own(
            self.db,
            notification_id=notification_id,
            recipient_id=user_id,
            organization_id=ctx.organization_id,
            is_app_admin=ctx.is_app_admin,
        )
        if notification is None:
            raise NotFoundError(
                message="Notification not found", details={"notification_id": str(notification_id)}
            )
        gate = await self.gate_for(ctx, notification)
        if not gate.visible:
            # The same rule a cross-tenant row already follows: a row the
            # reader may no longer see reads as absent, not as a 403.
            raise NotFoundError(
                message="Notification not found", details={"notification_id": str(notification_id)}
            )
        if notification.read_at is None:
            notification = await notification_repo.mark_read(
                self.db, notification, read_at=datetime.now(UTC)
            )
        await self._stop_case_calls(ctx, [notification.id])
        return notification, gate

    async def _stop_case_calls(self, ctx: AuthContext, ids: list[uuid.UUID]) -> None:
        from app.services.telephony.cases import cancel_pending_case_calls

        for outcome_id in await notification_repo.outcome_ids_for_notifications(
            self.db, ids=ids, user_id=self._require_caller(ctx), organization_id=ctx.organization_id
        ):
            await cancel_pending_case_calls(self.db, outcome_id, at=datetime.now(UTC))

    async def mark_all_read(
        self, ctx: AuthContext, *, after: tuple[datetime, uuid.UUID] | None = None
    ) -> MarkAllRead:
        """Mark the unread rows the caller can see, from `after` onwards.

        Only the visible ones are written. A row the read-time gate hides is not
        this caller's to clear: the gate reads *current* permissions, so a
        recipient demoted for a week and restored would find the security
        notices of that week already read and gone from their badge.

        Progress across a hidden prefix comes from `resume` instead, which is
        why it is returned: a caller holding `remaining` asks again from there,
        and each sweep covers a window the last one did not. `marked` is what
        the update actually changed, so two overlapping sweeps do not both claim
        the same rows.
        """
        user_id = self._require_caller(ctx)
        scan = await self._unread_scan(ctx, user_id, after=after)
        marked = await notification_repo.mark_ids_read(
            self.db, ids=scan.visible, read_at=datetime.now(UTC)
        )
        await self._stop_case_calls(ctx, scan.visible)
        return MarkAllRead(marked=marked, remaining=scan.truncated, resume=scan.resume)

    async def dismiss_one(self, ctx: AuthContext, notification_id: uuid.UUID) -> None:
        """Clear one row out of the caller's own inbox.

        404s a row they may not - or may no longer - see, and a row already
        dismissed, which `get_own` no longer returns: clearing something twice
        is not an error a person can act on, but it is also not a row this
        request found, and inventing a 204 for it would have the route claim
        an id it never resolved.
        """
        notification = await self._own_visible(ctx, notification_id)
        await notification_repo.dismiss(self.db, notification, dismissed_at=datetime.now(UTC))
        await self._stop_case_calls(ctx, [notification.id])

    async def clear_inbox(self, ctx: AuthContext) -> int:
        """Clear everything the caller can currently see, read or not.

        Bounded by `_DISMISS_CANDIDATE_CAP` rather than unbounded, and the
        count returned is what was actually dismissed - so a caller can tell an
        emptied inbox from a truncated one and ask again, which is the same
        distinction `mark_all_read` draws with its own cap.

        Deliberately the *listing's* rows, not the unread ones: what "clear"
        means to somebody looking at the panel is everything in the panel.

        It **pages**, for the reason `list_inbox` does. A single capped fetch
        starting at `after=None` is the same page every time, so a recipient
        whose newest thousand rows all fail the read-time gate - somebody
        demoted out of an audience, whose security notifications are still
        stored and no longer visible - would clear nothing, and every retry
        would re-read the same invisible page while the visible rows behind it
        stayed put. Walking the cursor is what reaches them.

        How far it walks is `_DISMISS_SCAN_LIMIT`, which is a different number
        from the dismissal cap and says so there: a backlog of invisible rows
        deeper than that leaves the visible ones behind it out of this button's
        reach, and neither an unbounded walk nor dismissing rows the gate hid
        is a better answer than saying so.
        """
        user_id = self._require_caller(ctx)
        visible_ids: list[uuid.UUID] = []
        cursor: tuple[datetime, uuid.UUID] | None = None
        scanned = 0
        while scanned < _DISMISS_SCAN_LIMIT:
            batch = await notification_repo.list_inbox_page(
                self.db,
                recipient_id=user_id,
                organization_id=ctx.organization_id,
                is_app_admin=ctx.is_app_admin,
                after=cursor,
                limit=_DISMISS_CANDIDATE_CAP,
            )
            if not batch:
                break
            scanned += len(batch)
            cache = await self._build_gate_cache(ctx, batch)
            for row in batch:
                gate = await self.gate_for(ctx, row, cache)
                if gate.visible:
                    visible_ids.append(row.id)
            # Enough to dismiss, or the listing is exhausted. A short batch is
            # the end of it; a full one is not, however many were visible.
            if len(visible_ids) >= _DISMISS_CANDIDATE_CAP or len(batch) < _DISMISS_CANDIDATE_CAP:
                break
            cursor = (batch[-1].created_at, batch[-1].id)
        marked = await notification_repo.dismiss_ids(
            self.db, ids=visible_ids, dismissed_at=datetime.now(UTC)
        )
        await self._stop_case_calls(ctx, visible_ids)
        return marked

    async def _own_visible(self, ctx: AuthContext, notification_id: uuid.UUID) -> Notification:
        """One of the caller's own rows, or `NotFoundError`.

        Both halves of "not found" answer the same way, and that is the point:
        a row belonging to somebody else and a row this reader's *current*
        standing no longer passes (Decision 7) are indistinguishable from
        outside, so neither leaks the fact that the other exists.
        """
        user_id = self._require_caller(ctx)
        notification = await notification_repo.get_own(
            self.db,
            notification_id=notification_id,
            recipient_id=user_id,
            organization_id=ctx.organization_id,
            is_app_admin=ctx.is_app_admin,
        )
        if notification is None or not (await self.gate_for(ctx, notification)).visible:
            raise NotFoundError(
                message="Notification not found", details={"notification_id": str(notification_id)}
            )
        return notification

    # -- preferences (Decision 4) -----------------------------------------

    async def list_preferences(self, ctx: AuthContext) -> list[PreferenceItem]:
        """Every `(event_type, channel)` pair this page may show a switch for.

        Mandatory event types (`security_event`, `configuration_changed`) and
        the four legacy-column pairs (the email channel of `budget_exceeded`,
        `approval_requested`, `usage_report`, `agent_usage_report`) are never
        in this list - the first has no preference at all, the second is
        still `PATCH /users/me`'s (Decision 4). A pair with no stored row
        defaults enabled.
        """
        user_id = self._require_caller(ctx)
        stored = await notification_repo.list_channel_preferences(self.db, user_id=user_id)
        stored_map = {(row.event_type, row.channel): row.enabled for row in stored}
        # `NotificationEventType`'s own declared order, not the frozenset's -
        # a set iterates in an order nothing promises, and a page re-sorting
        # its own toggles between one load and the next is not a page anyone
        # can scan.
        return [
            PreferenceItem(
                event_type=event_type,
                channel=channel,
                enabled=stored_map.get((event_type.value, channel.value), True),
            )
            for event_type in NotificationEventType
            for channel in NotificationChannel
            if (event_type, channel) in _TOGGLABLE_PAIRS
        ]

    async def update_preference(
        self,
        ctx: AuthContext,
        *,
        event_type: NotificationEventType,
        channel: NotificationChannel,
        enabled: bool,
    ) -> PreferenceItem:
        """Upsert one pair - the whole of `PATCH`, per Decision 4.

        Raises:
            BadRequestError: `event_type` is mandatory or `(event_type,
                channel)` is one of the four legacy-column pairs - refused
                rather than silently writing a row nothing ever reads, which
                is what accepting it here would otherwise do.
        """
        user_id = self._require_caller(ctx)
        if (event_type, channel) not in _TOGGLABLE_PAIRS:
            raise BadRequestError(
                message="This event type is not preference-controlled here",
                details={"event_type": event_type.value, "channel": channel.value},
            )
        row = await notification_repo.upsert_channel_preference(
            self.db,
            user_id=user_id,
            event_type=event_type.value,
            channel=channel.value,
            enabled=enabled,
        )
        return PreferenceItem(event_type=event_type, channel=channel, enabled=row.enabled)

    async def update_preferences(
        self, ctx: AuthContext, items: list[PreferenceItem]
    ) -> list[PreferenceItem]:
        """Upsert several pairs in one transaction - the whole of `PUT`.

        Everything is validated before anything is written, so a refusal
        leaves the stored preferences untouched. Returns every switchable
        pair, read back in this session so it includes the new values.

        Raises:
            BadRequestError: a pair is mandatory, one of the four
                legacy-column pairs, or appears more than once.
        """
        user_id = self._require_caller(ctx)
        unswitchable = [
            {"event_type": item.event_type.value, "channel": item.channel.value}
            for item in items
            if (item.event_type, item.channel) not in _TOGGLABLE_PAIRS
        ]
        if unswitchable:
            raise BadRequestError(
                message="Some event types are not preference-controlled here",
                details={"pairs": unswitchable},
            )
        counts = Counter((item.event_type.value, item.channel.value) for item in items)
        repeated = [
            {"event_type": event_type, "channel": channel}
            for (event_type, channel), count in sorted(counts.items())
            if count > 1
        ]
        if repeated:
            raise BadRequestError(
                message="Each event type and channel may appear only once",
                details={"pairs": repeated},
            )
        await notification_repo.upsert_channel_preferences(
            self.db,
            user_id=user_id,
            pairs=[(item.event_type.value, item.channel.value, item.enabled) for item in items],
        )
        return await self.list_preferences(ctx)

    @staticmethod
    def _require_caller(ctx: AuthContext) -> uuid.UUID:
        if ctx.user_id is None:
            raise AuthorizationError(message="Notifications require a signed-in caller")
        return ctx.user_id

    # -- the gate-aware predicate itself ---------------------------------

    async def _build_gate_cache(
        self, ctx: AuthContext, notifications: list[Notification]
    ) -> _GateCache:
        """Resolve every `COLLECTIONS_VIEW`/`ANNOUNCEMENT_AUDIENCE` row's
        dependency once for the whole batch, ahead of the per-row `gate_for`
        calls that follow - one query per *distinct* collection or
        announcement in the batch, not one per row, even when several rows
        (an ingestion outcome and its own sync summary; several recipients of
        one announcement) share the same one."""
        collection_ids: set[uuid.UUID] = set()
        announcement_ids: set[uuid.UUID] = set()
        artifact_ids: set[uuid.UUID] = set()
        mentions: dict[tuple[uuid.UUID, uuid.UUID | None], set[uuid.UUID]] = {}
        workflow_ids: set[uuid.UUID] = set()
        project_ids: set[uuid.UUID] = set()
        conversation_ids: set[uuid.UUID] = set()
        table_ids: set[uuid.UUID] = set()
        criterion_sources: dict[uuid.UUID, CriterionSources] = {}
        housekeeping: dict[str, set[uuid.UUID]] = {}
        memory_contexts: dict[uuid.UUID, MemoryInboxContext] = {}
        for notification in notifications:
            context = notification.render_context or {}
            for room_id in context.get("approval_room_ids", ()):
                with contextlib.suppress(ValueError):
                    conversation_ids.add(uuid.UUID(str(room_id)))
            if "project_id" in context:
                with contextlib.suppress(ValueError):
                    project_ids.add(uuid.UUID(str(context["project_id"])))
            gate = content_gate_for(NotificationEventType(notification.event_type))
            if gate is ContentGate.IMPROVEMENT_CRITERIA and context.get("criteria"):
                # Missing or malformed provenance cannot authorize stored grade text.
                with contextlib.suppress(ValidationError):
                    criterion_sources[notification.id] = CriterionSources.model_validate(
                        context.get("criterion_sources")
                    )
            if (
                gate is ContentGate.SHARED_CONVERSATION
                and context.get("resource_kind") == "conversation"
            ):
                with contextlib.suppress(ValueError):
                    conversation_ids.add(uuid.UUID(str(context.get("resource_id"))))
            if gate is ContentGate.HOUSEKEEPING_RESOURCE:
                with contextlib.suppress(ValueError):
                    housekeeping.setdefault(str(context.get("resource_kind")), set()).add(
                        uuid.UUID(str(context.get("resource_id")))
                    )
            if gate is ContentGate.TABLES_VIEW or (
                gate is ContentGate.SHARED_CONVERSATION
                and context.get("resource_kind") == "table_record"
            ):
                with contextlib.suppress(ValueError):
                    table_ids.add(uuid.UUID(str(context.get("table_id"))))
            if (
                gate is ContentGate.SHARED_MEMORY
                and notification.organization_id == ctx.organization_id
                and can_read_shared_memory(ctx)
            ):
                with contextlib.suppress(ValidationError):
                    memory_contexts[notification.id] = MemoryInboxContext.model_validate(context)
            if gate is ContentGate.WORKFLOWS_VIEW:
                with contextlib.suppress(ValueError):
                    workflow_ids.add(
                        uuid.UUID(str((notification.render_context or {}).get("workflow_id")))
                    )
            if (
                gate is ContentGate.SHARED_CONVERSATION
                and context.get("resource_kind") == "app_comment"
                and notification.organization_id == ctx.organization_id
            ):
                with contextlib.suppress(ValueError):
                    app_id = uuid.UUID(str(context.get("artifact_id")))
                    version_id = (
                        uuid.UUID(str(context["version_id"])) if context.get("version_id") else None
                    )
                    mentions.setdefault((app_id, version_id), set()).add(notification.id)
            if gate is ContentGate.ARTIFACTS_VIEW:
                with contextlib.suppress(ValueError):
                    artifact_ids.add(
                        uuid.UUID(str((notification.render_context or {}).get("artifact_id")))
                    )
            if gate is ContentGate.COLLECTIONS_VIEW:
                raw_collection_id = (notification.render_context or {}).get("collection_id")
                if raw_collection_id:
                    # Nothing this service writes produces a malformed value,
                    # but `render_context` is a JSONB blob with no schema
                    # enforcement - one is treated the same as a collection
                    # that no longer exists, silently.
                    with contextlib.suppress(ValueError):
                        collection_ids.add(uuid.UUID(str(raw_collection_id)))
            elif (
                gate is ContentGate.ANNOUNCEMENT_AUDIENCE
                and notification.announcement_id is not None
            ):
                announcement_ids.add(notification.announcement_id)

        kb_by_id = await knowledge_base_repo.get_by_ids(self.db, list(collection_ids))
        kb_access_by_id = {
            kb_id: await readable_kb(self.db, ctx, kb) for kb_id, kb in kb_by_id.items()
        }
        announcements = await notification_repo.get_announcements(self.db, list(announcement_ids))
        announcement_visible_by_id = {
            announcement.id: await self._resolve_announcement_visible(ctx, announcement)
            for announcement in announcements
        }
        pages = {
            artifact.id: artifact
            for artifact in await artifact_repo.get_by_ids(
                self.db,
                sorted(artifact_ids | {app_id for app_id, _ in mentions}),
                organization_id=ctx.organization_id,
            )
        }
        artifact_visible_by_id = {
            key: await resolve_access(
                self.db, ctx, pages[key], Perm.ARTIFACTS_VIEW, resource_type=ARTIFACT
            )
            for key in artifact_ids
            if key in pages
        }
        app_mentions: set[uuid.UUID] = set()
        if mentions:
            from app.services.artifact_discussion import ArtifactDiscussion

            discussion = ArtifactDiscussion(self.db)
            for (app_id, version_id), notice_ids in mentions.items():
                page = pages.get(app_id)
                if (
                    page
                    and page.archived_at is None
                    and await discussion.access(ctx, page, version_id) != "hidden"
                ):
                    app_mentions.update(notice_ids)
        workflow_visible_by_id = {
            workflow.id: await resolve_access(
                self.db, ctx, workflow, Perm.WORKFLOWS_VIEW, resource_type=WORKFLOW
            )
            for workflow in await workflow_repo.get_by_ids(
                self.db, sorted(workflow_ids), organization_id=ctx.organization_id
            )
        }
        project_visible_by_id = {
            project.id: await resolve_access(
                self.db, ctx, project, Perm.PROJECTS_VIEW, resource_type=PROJECT
            )
            for project in await project_repo.get_many(
                self.db, sorted(project_ids), organization_id=ctx.organization_id
            )
        }
        table_visible_by_id = {
            table.id: await resolve_access(
                self.db, ctx, table, Perm.TABLES_VIEW, resource_type=TABLE
            )
            for table in await virtual_table_repo.get_tables_by_ids(
                self.db, sorted(table_ids), organization_id=ctx.organization_id
            )
        }
        datasets, _ = await criterion_source_access(
            self.db,
            ctx,
            dataset_ids={source.dataset_id for source in criterion_sources.values()},
            skill_ids=set(),
        )
        skills = (
            (
                await readable_criterion_skill_ids(
                    self.db,
                    ctx,
                    {id_ for source in criterion_sources.values() for id_ in source.skill_ids},
                )
            )
            if datasets
            else set()
        )
        memory_wording = (
            await inbox_wording(
                self.db,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                contexts=memory_contexts,
            )
            if ctx.user_id is not None and memory_contexts
            else {}
        )
        return _GateCache(
            kb_by_id=kb_by_id,
            kb_access_by_id=kb_access_by_id,
            announcement_visible_by_id=announcement_visible_by_id,
            artifact_visible_by_id=artifact_visible_by_id,
            app_mentions=app_mentions,
            workflow_visible_by_id=workflow_visible_by_id,
            project_visible_by_id=project_visible_by_id,
            conversation_visible_by_id=await self._conversation_visibility(ctx, conversation_ids),
            table_visible_by_id=table_visible_by_id,
            criterion_visible_by_id={
                notification_id: source.dataset_id in datasets and set(source.skill_ids) <= skills
                for notification_id, source in criterion_sources.items()
            },
            housekeeping_actionable=await self._housekeeping_actionable(ctx, housekeeping),
            digest_visible_by_id={
                notification.id: await self._digest_visible(ctx, notification)
                for notification in notifications
                if content_gate_for(NotificationEventType(notification.event_type))
                is ContentGate.HOUSEKEEPING_DIGEST
            },
            memory_wording_by_id=memory_wording,
        )

    async def _conversation_visibility(
        self, ctx: AuthContext, ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, bool]:
        # Conversation writes notify, so importing its service at module load
        # time would make the two domains cyclic.
        from app.services.conversation import ConversationService

        if not ids:
            return {}
        visible = await ConversationService(self.db).visible_conversation_ids(ctx, ids)
        return {conversation_id: conversation_id in visible for conversation_id in ids}

    async def answers_own_call(self, ctx: AuthContext, notification: Notification) -> bool:
        """Whether this notice offers `ctx` their own platform call that still waits.

        Once they have answered it, the rest of the batch is somebody else's to decide.
        """
        if notification.organization_id is None or approvable_by(notification) != ctx.user_id:
            return False
        raw = (notification.render_context or {}).get(APPROVABLE_CALLS)
        if not isinstance(raw, list):
            return False
        for approval_id in raw:
            with contextlib.suppress(ValueError):
                approval = await agent_run_repo.get_approval(
                    self.db,
                    uuid.UUID(str(approval_id)),
                    organization_id=notification.organization_id,
                )
                if approval is None or approval.status != ApprovalStatus.PENDING.value:
                    continue
                from app.services.approvals import answers_for, runs_as_its_person

                run = await agent_run_repo.get_run(
                    self.db, approval.run_id, organization_id=notification.organization_id
                )
                if (
                    run is not None
                    and answers_for(ctx, run.user_id)
                    and runs_as_its_person(
                        always_asks=approval.always_asks, platform_call=approval.platform_call
                    )
                ):
                    return True
        return False

    async def gate_for(
        self, ctx: AuthContext, notification: Notification, cache: _GateCache | None = None
    ) -> _Gate:
        """Decision 7's recheck for one row, against `ctx`'s *current* standing.

        Public rather than the four read paths' private helper: the email
        channel re-derives its own template at send time
        (`notification_delivery.py`'s `_render`, for `approval_requested`
        alone) but was applying no recheck at all for every other gated
        event type - a `usage_report` queued while its recipient still held
        `runs:view` would otherwise still be mailed after they no longer
        did. One gate, read by both channels, is what keeps that from being
        two answers to the same question that can disagree.

        `cache`, when given, is `_build_gate_cache`'s per-page batching - the
        read paths checking several rows at once build one and pass it in.
        A caller checking a single row on its own (`mark_one_read`,
        `notification_delivery.py`'s send-time recheck) gets one built just
        for it.
        """
        if cache is None:
            cache = await self._build_gate_cache(ctx, [notification])
        context = notification.render_context or {}
        for quoted in context.get("approval_room_ids", ()):
            # Even an app administrator or the original caller may have left
            # since this was queued. Never render a notice from a lost room.
            try:
                room_id = uuid.UUID(str(quoted))
            except ValueError:
                return _Gate(visible=False)
            if not cache.conversation_visible_by_id.get(room_id, False):
                return _Gate(visible=False)
        if "project_id" in context:
            try:
                project_id = uuid.UUID(str(context["project_id"]))
            except ValueError:
                return _Gate(visible=False)
            if not cache.project_visible_by_id.get(project_id, False):
                return _Gate(visible=False)
        gate = content_gate_for(NotificationEventType(notification.event_type))
        if gate is ContentGate.SHARED_CONVERSATION:
            # Existing group-share notices retain their catalog policy. A direct
            # conversation share names a private thread and must still reach it, and
            # a comment's mention quotes a record of a table that must still open.
            if context.get("resource_kind") == "app_comment":
                return _Gate(visible=notification.id in cache.app_mentions)
            if context.get("resource_kind") == "table_record":
                try:
                    table_id = uuid.UUID(str(context.get("table_id")))
                except ValueError:
                    return _Gate(visible=False)
                return _Gate(visible=cache.table_visible_by_id.get(table_id, False))
            if context.get("resource_kind") != "conversation":
                return _Gate(visible=True)
            try:
                conversation_id = uuid.UUID(str(context.get("resource_id")))
            except ValueError:
                return _Gate(visible=False)
            return _Gate(visible=cache.conversation_visible_by_id.get(conversation_id, False))
        if gate is ContentGate.NONE:
            return _Gate(visible=True)
        if gate is ContentGate.IMPROVEMENT_CRITERIA:
            return _Gate(
                visible=not context.get("criteria")
                or cache.criterion_visible_by_id.get(notification.id, False)
            )
        if gate is ContentGate.DEGRADE:
            render_context = notification.render_context or {}
            presentation = degrade_presentation_for(
                ctx,
                answers_own_call=not PrincipalService.holds(ctx, Perm.APPROVALS_DECIDE)
                and await self.answers_own_call(ctx, notification),
                agent_name=render_context.get("agent_name", "An agent"),
            )
            return _Gate(
                visible=True,
                strip_context_url=presentation.strip_context_url,
                summary_override=presentation.summary_override,
            )
        if gate is ContentGate.ORG_ADMIN_OR_APP_ADMIN:
            principal = PrincipalService.context_facts(ctx)
            decision = AuthorizationService(self.db).decide(
                principal,
                Action.NOTIFICATION_ORG_ADMIN_CONTENT,
                NotificationContentTarget(organization_id=notification.organization_id),
            )
            return _Gate(visible=decision.allowed)
        if gate is ContentGate.APP_ADMIN:
            return _Gate(visible=app_admin_visible(ctx))
        if gate is ContentGate.RUNS_VIEW:
            return _Gate(visible=runs_view_visible(ctx))
        if gate is ContentGate.COLLECTIONS_VIEW:
            return _Gate(visible=self._collections_visible(ctx, notification, cache))
        if gate is ContentGate.ANNOUNCEMENT_AUDIENCE:
            return _Gate(visible=self._announcement_visible(notification, cache))
        if gate is ContentGate.ARTIFACTS_VIEW:
            return _Gate(visible=self._artifact_visible(ctx, notification, cache))
        if gate is ContentGate.SHARED_MEMORY:
            words = cache.memory_wording_by_id.get(notification.id)
            return (
                _Gate(visible=True, summary_override=words.summary, wording_override=words.params)
                if words is not None
                else _Gate(visible=False)
            )
        if gate is ContentGate.WORKFLOWS_VIEW:
            return _Gate(visible=self._workflow_visible(ctx, notification, cache))
        if gate is ContentGate.CHANNELS_MANAGE:
            return _Gate(visible=channels_manage_visible(ctx))
        if gate is ContentGate.HOUSEKEEPING_DIGEST:
            return _Gate(visible=cache.digest_visible_by_id.get(notification.id, False))
        if gate is ContentGate.HOUSEKEEPING_RESOURCE:
            try:
                key = (
                    str(context.get("resource_kind")),
                    uuid.UUID(str(context.get("resource_id"))),
                )
            except ValueError:
                return _Gate(visible=False)
            return _Gate(visible=key in cache.housekeeping_actionable)
        if gate is ContentGate.MEMBERS_MANAGE:
            return _Gate(visible=members_manage_visible(ctx))
        if gate is ContentGate.TABLES_VIEW:
            try:
                table_id = uuid.UUID(str(context.get("table_id")))
            except ValueError:
                return _Gate(visible=False)
            return _Gate(visible=cache.table_visible_by_id.get(table_id, False))
        raise AssertionError(f"unhandled content gate: {gate}")  # pragma: no cover

    def _collections_visible(
        self, ctx: AuthContext, notification: Notification, cache: _GateCache
    ) -> bool:
        """`render_context["collection_id"]` is this event's own contract
        (Decision 1): the knowledge base an ingestion outcome is about, read
        back via `cache` (built by `_build_gate_cache`) rather than trusted
        from anywhere else."""
        if PrincipalService.app_admin_bypass_for(ctx):
            # The same admission every other gate in `gate_for` gives an app
            # admin, and the one this gate cannot reach through
            # `readable_kb`: an ingestion outcome with no initiator is
            # written to `_administrator_ids`, which includes every app
            # admin - who hold no membership row, so `resolve_access`
            # refuses the collection on the organization mismatch alone and
            # hides a row they were deliberately sent.
            return True
        render_context = notification.render_context or {}
        raw_collection_id = render_context.get("collection_id")
        if raw_collection_id is None:
            return False
        if raw_collection_id == "":
            # `NotificationService`'s ingestion-outcome writes stamp this
            # literal empty string whenever the FK they read
            # (`doc.knowledge_base_id`) is already null at write time - and
            # that is ambiguous on its own. A source that never had a
            # collection assigned reads back null the same way one whose
            # collection was deleted (`ondelete="SET NULL"`) mid-ingestion
            # does, in the gap between the FK read and this write. `doc
            # .collection_name` is a plain column, independent of that FK,
            # so it still holds the name in the second case - its presence
            # is what tells the two apart.
            if not render_context.get("collection_name"):
                # Genuinely never assigned: there is nothing to recheck
                # access against, and the audience was already narrowed to
                # the initiator or an org admin when this was written.
                return True
            # The collection existed and is gone, so there is no live grant
            # left to check - fall back to the same escalation roles
            # `ORG_ADMIN_OR_APP_ADMIN` checks elsewhere in this method,
            # rechecked fresh against the caller's *current* standing rather
            # than trusting who was an admin when this was written. That
            # freshness is what a live collection already gets for free,
            # from `readable_kb`'s own fresh recheck below.
            return org_escalation_visible(ctx)
        try:
            collection_id = uuid.UUID(str(raw_collection_id))
        except ValueError:
            # Nothing this service writes produces one, but `render_context`
            # is a JSONB blob with no schema enforcement - a malformed value
            # is treated the same as a collection that no longer exists,
            # rather than a 500 that takes the rest of the caller's inbox
            # down with this one row.
            return False
        if collection_id not in cache.kb_by_id:
            return False
        # `cache.kb_access_by_id` is `readable_kb`'s own check
        # (`collection_access.py`), not the raw `resolve_access` call it
        # wraps: a personal knowledge base is owner-only by construction,
        # and `resolve_access` alone has no notion of that - an org admin
        # whose `collections:view` scope is `ALL` would pass the generic
        # grant check for a colleague's personal collection, leaking that
        # its ingestion notifications (filenames, outcomes) exist at all.
        return cache.kb_access_by_id.get(collection_id, False)

    @staticmethod
    def _artifact_visible(ctx: AuthContext, notification: Notification, cache: _GateCache) -> bool:
        """`render_context["artifact_id"]` is this event's own contract: the page it is
        about, rechecked against the reader's standing now - a page they may no longer
        open, or that is gone, hides the row. The page's previous owner
        (`render_context["previous_owner_id"]`) always sees it: they knew its title, and
        handing a private page over is what took their access away."""
        if (notification.render_context or {}).get("previous_owner_id") == str(ctx.user_id):
            return True
        try:
            artifact_id = uuid.UUID(str((notification.render_context or {}).get("artifact_id")))
        except ValueError:
            return False
        return cache.artifact_visible_by_id.get(artifact_id, False)

    async def _housekeeping_actionable(
        self, ctx: AuthContext, ids_by_type: dict[str, set[uuid.UUID]]
    ) -> set[tuple[str, uuid.UUID]]:
        """The resources housekeeping notices name that the reader may still act on."""
        from app.services.housekeeping.visibility import actionable_ids

        return {
            (resource_type, resource_id)
            for resource_type, ids in ids_by_type.items()
            for resource_id in await actionable_ids(self.db, ctx, resource_type, sorted(ids))
        }

    async def _digest_visible(self, ctx: AuthContext, notification: Notification) -> bool:
        """Whether the reader still holds the standing a weekly digest was written for.

        The organization's part needs an owner or admin, amounts need access to
        spending, and every resource it names that still exists must be one the
        reader may still act on.
        """
        from app.services.housekeeping.visibility import actionable_ids, may_see_money

        context = notification.render_context or {}
        if context.get("organization") and not (ctx.is_app_admin or ctx.role in _ESCALATION_ROLES):
            return False
        if context.get("amounts") and not may_see_money(ctx):
            return False
        named: dict[str, set[uuid.UUID]] = {}
        items = context.get("items")
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                return False
            kind = str(item.get("resource_type"))
            if kind not in housekeeping_repo.RESOURCE_MODELS:
                return False
            try:
                named.setdefault(kind, set()).add(uuid.UUID(str(item.get("resource_id"))))
            except ValueError:
                return False
        for kind, ids in named.items():
            existing = {
                row.id
                for row in await housekeeping_repo.resources(
                    self.db,
                    organization_id=ctx.organization_id,
                    resource_type=kind,
                    ids=sorted(ids),
                )
            }
            if existing - await actionable_ids(self.db, ctx, kind, sorted(existing)):
                return False
        return True

    @staticmethod
    def _workflow_visible(ctx: AuthContext, notification: Notification, cache: _GateCache) -> bool:
        """`render_context["workflow_id"]` is this event's own contract: the workflow it is
        about, rechecked against the reader's standing now - one they may no longer view,
        or that is gone, hides the row. An app admin was sent it as one of the `admins`
        audience and holds no membership to check, so it stays visible to them."""
        if PrincipalService.app_admin_bypass_for(ctx):
            return True
        try:
            workflow_id = uuid.UUID(str((notification.render_context or {}).get("workflow_id")))
        except ValueError:
            return False
        return cache.workflow_visible_by_id.get(workflow_id, False)

    def _announcement_visible(self, notification: Notification, cache: _GateCache) -> bool:
        if notification.announcement_id is None:
            return False
        return cache.announcement_visible_by_id.get(notification.announcement_id, False)

    async def _resolve_announcement_visible(
        self, ctx: AuthContext, announcement: Announcement
    ) -> bool:
        """The actual audience check `_announcement_visible` used to run per
        row - now run once per distinct announcement in a batch, by
        `_build_gate_cache`."""
        # `ctx.user_id` is already guaranteed non-null here - every caller of
        # `gate_for` goes through `_require_caller` first.
        assert ctx.user_id is not None
        spec = announcement.audience_spec or {}
        roles = announcement_audience_roles(spec.get("role"))
        organizations = spec.get("organizations")
        if organizations == "all":
            return await member_repo.has_any_membership(self.db, user_id=ctx.user_id, roles=roles)
        if not isinstance(organizations, list):
            # The same "a JSONB blob has no schema" rule the element-level
            # `except ValueError` below already applies, one level up: the
            # collection itself can be any JSON value, and iterating a
            # number raises a `TypeError` that takes down every inbox read
            # that touches this announcement.
            return False
        org_ids = []
        for value in organizations or []:
            try:
                org_ids.append(uuid.UUID(str(value)))
            except ValueError:
                # `audience_spec` is a JSONB blob with no schema enforcement -
                # a malformed entry is treated the same as one naming no
                # organization at all, rather than a 500 that takes the rest
                # of the caller's inbox down with this one row.
                continue
        if not org_ids:
            return False
        return await member_repo.has_membership_in_any(
            self.db, user_id=ctx.user_id, organization_ids=org_ids, roles=roles
        )
