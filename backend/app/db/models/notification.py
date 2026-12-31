"""A per-recipient row a person can read and mark read (#1598).

Every event this feature covers - budget, approvals, run completion, ingestion,
security, configuration changes, reports, an app admin's own announcement -
resolves to one row here per person it is addressed to. The row existing *is*
the in-app delivery; nothing further has to succeed for it to show up in an
inbox. An external channel has a separate, independently settled
:class:`app.db.models.notification_delivery.NotificationDelivery` row, because
only that part can fail independently of the write that created this one - see
`docs/design/notification-center-plan.md`, Decisions 2 and 3.
"""

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class NotificationEventType(enum.StrEnum):
    """Every event this feature covers, code-defined rather than admin-configured.

    The mapping from a value here to its producer, default audience, content
    gate and mandatory-ness is a table in code
    (:mod:`app.services.notification_catalog`, added alongside the write path),
    not a form an admin fills in. This enum is only the vocabulary the schema's
    CHECK constraints hold every row to.
    """

    BUDGET_EXCEEDED = "budget_exceeded"
    APPROVAL_REQUESTED = "approval_requested"
    RUN_COMPLETED = "run_completed"
    RUN_FAILED = "run_failed"
    INGESTION_COMPLETED = "ingestion_completed"
    INGESTION_FAILED = "ingestion_failed"
    USAGE_REPORT = "usage_report"
    AGENT_USAGE_REPORT = "agent_usage_report"
    SECURITY_EVENT = "security_event"
    CONFIGURATION_CHANGED = "configuration_changed"
    ANNOUNCEMENT = "announcement"
    ARTIFACT_VERSION_PUBLISHED = "artifact_version_published"
    RESOURCE_SHARED = "resource_shared"
    BUDGET_WARNING = "budget_warning"
    MCP_SERVER_DOWN = "mcp_server_down"
    MCP_SERVER_RECOVERED = "mcp_server_recovered"
    BACKGROUND_TASK_PAUSED = "background_task_paused"
    EVAL_SUITE_FAILED = "eval_suite_failed"
    PROMOTION_OVERRIDDEN = "promotion_overridden"
    SHARED_CHANGE_APPLIED = "shared_change_applied"
    # Written by a workflow's `notification.send` step. Its audience is the step's
    # own recipient list, already checked against the workflow's reach, rather
    # than a setting on an agent (#1789).
    WORKFLOW_NOTIFICATION = "workflow_notification"
    # A page changed hands: told to its old and its new owner (#1974).
    ARTIFACT_OWNER_CHANGED = "artifact_owner_changed"
    # Somebody asked a page's owner to share it, or to confirm a version (#1974).
    ARTIFACT_SHARE_REQUESTED = "artifact_share_requested"
    CAPABILITY_REQUESTED = "capability_requested"
    SUGGESTION = "suggestion"
    FINDING = "finding"
    IMPROVEMENT_FINISHED = "improvement_finished"
    EVAL_SUITE_REEVALUATED = "eval_suite_reevaluated"
    EVAL_RUN_FINISHED = "eval_run_finished"
    CASE_GENERATION_FINISHED = "case_generation_finished"
    # A workflow's log crossed an alert rule's threshold in its window.
    WORKFLOW_LOG_ALERT = "workflow_log_alert"
    MEMORY_DEADLINE_CHANGE = "memory_deadline_change"
    # Somebody named the recipient with `@` in a chat they can open (#3746).
    MENTIONED = "mentioned"
    # Somebody asked to put an agent behind a bot that answers people with no account:
    # told to those who hold `channels:manage`, and the answer to the one who asked.
    CHANNEL_BINDING_REQUESTED = "channel_binding_requested"
    CHANNEL_BINDING_DECIDED = "channel_binding_decided"
    # Somebody reported a message, or blocked its author: told to those who hold
    # `members:manage`, who dismiss the report or remove the message.
    CONTENT_REPORTED = "content_reported"
    # A workflow waits on a person: a `human.approval` or `mcp.call` step's approval,
    # or a question its agent step asked. Apart from `WORKFLOW_NOTIFICATION`, so a
    # person can be told of these in a chat without every step's message (#3938).
    WORKFLOW_INPUT_REQUESTED = "workflow_input_requested"
    # An agent filling a table column left cells it was unsure of: one a column a day (#3900).
    TABLE_CELLS_REVIEW = "table_cells_review"


class InboxPart(enum.StrEnum):
    """Where one notification stands in the Inbox, which shows each matter once.

    `WAITING` asks its reader for something and stays until that is settled or put
    away. `NEWS` only informs, and is `DONE` once read. `ELSEWHERE` is a matter the
    Inbox already lists as itself - an approval, a question, a suggestion - or one
    that only closes another entry, so it has no entry of its own.
    """

    WAITING = "waiting"
    NEWS = "news"
    DONE = "done"
    ELSEWHERE = "elsewhere"


WAITING_EVENT_TYPES: frozenset[NotificationEventType] = frozenset(
    {
        NotificationEventType.RUN_FAILED,
        NotificationEventType.BUDGET_EXCEEDED,
        NotificationEventType.CAPABILITY_REQUESTED,
        NotificationEventType.ARTIFACT_SHARE_REQUESTED,
        NotificationEventType.CHANNEL_BINDING_REQUESTED,
        NotificationEventType.CONTENT_REPORTED,
        NotificationEventType.TABLE_CELLS_REVIEW,
        NotificationEventType.MEMORY_DEADLINE_CHANGE,
        NotificationEventType.INGESTION_FAILED,
        NotificationEventType.MCP_SERVER_DOWN,
        NotificationEventType.EVAL_SUITE_FAILED,
        NotificationEventType.WORKFLOW_LOG_ALERT,
        NotificationEventType.BACKGROUND_TASK_PAUSED,
    }
)

ELSEWHERE_EVENT_TYPES: frozenset[NotificationEventType] = frozenset(
    {
        # Only for a reader who may decide it: anybody else has no approval in their
        # Inbox, so for them the request is news (`NotificationCenterService.list_inbox`).
        NotificationEventType.APPROVAL_REQUESTED,
        NotificationEventType.WORKFLOW_INPUT_REQUESTED,
        NotificationEventType.SUGGESTION,
        # A finding is a suggestion of its own; the morning briefing, which is written
        # under the same event type, is not (`BRIEFING_OCCURRENCE`).
        NotificationEventType.FINDING,
        # Its outage's entry goes away with it.
        NotificationEventType.MCP_SERVER_RECOVERED,
    }
)

BRIEFING_OCCURRENCE = "briefing"
"""What the occurrence of a morning briefing starts with, and no finding's does."""


class NotificationChannel(enum.StrEnum):
    """A channel a notification reaches a recipient through.

    `notification_preferences.channel` (Decision 4) holds every value, since a
    person can turn each off independently. `notification_deliveries.channel`
    (Decision 3) holds external channels - in-app has no delivery row, because
    the :class:`Notification` row itself is the in-app delivery. `PUSH` is Web
    Push to every browser the person subscribed (#2097).
    """

    IN_APP = "in_app"
    EMAIL = "email"
    PUSH = "push"
    SLACK = "slack"
    TELEGRAM = "telegram"
    MATTERMOST = "mattermost"
    TEAMS = "teams"
    SMS = "sms"
    IMESSAGE = "imessage"
    DISCORD = "discord"


CHAT_NOTIFICATION_CHANNELS = frozenset(
    {
        NotificationChannel.SLACK,
        NotificationChannel.TELEGRAM,
        NotificationChannel.MATTERMOST,
        NotificationChannel.TEAMS,
        NotificationChannel.SMS,
        NotificationChannel.IMESSAGE,
        NotificationChannel.DISCORD,
    }
)


class Notification(Base, TimestampMixin):
    """One event, addressed to one recipient."""

    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Null for a deployment-wide event with no tenant to scope it to
    # (`configuration_changed`, and any `security_event` row addressed to a
    # deployment app admin rather than an organization's own admins) - see
    # Decision 2. `GET /notifications` matches a row whose organization_id is
    # null regardless of the caller's active organization, the same way an app
    # admin's own authority is not organization-scoped.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    recipient_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # The dedup key from Decision 1's catalog table - a run id, an
    # `(document id, ingestion_attempt)` pair joined with `:`, an
    # `AppAdminAuditLog` id, and so on. Enforced unique per
    # `(recipient_user_id, event_type)` below, so a retried trigger for the same
    # fact is a no-op insert, not a second row.
    occurrence_id: Mapped[str] = mapped_column(String(255), nullable=False)
    # Pre-rendered at write time by the code that already knows what is and is
    # not safe to show - never a raw comment, file name or secret value passed
    # through unchecked.
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    context_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The typed template variables the row's `EmailKey` needs to re-render at
    # send time, frozen at write time - not re-derived, so a delayed retry
    # describes the same numbers it was generated with rather than whatever is
    # true by the time it finally sends (Decision 2/3).
    render_context: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # This recipient's in-app preference for this (event_type, IN_APP) pair,
    # resolved once at write time (Decision 4). An email-only row still gets a
    # notifications row - it is also the dedup anchor regardless of which
    # channels end up active - it is simply never returned by the inbox, the
    # unread count or mark-all-read, all three of which filter on this column.
    in_app_visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # The announcement this row fans out from, when event_type=announcement.
    # SET NULL rather than CASCADE: Decision 8 deliberately excludes
    # `announcements` from the retention sweep specifically so "what did an app
    # admin send" outlives the individual deliveries it produced, and a
    # dangling reference here would not make a written, frozen `summary`
    # unreadable.
    announcement_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("announcements.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    outcome_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("outcomes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The shared state this delivery belongs to (#2575): settling the outcome clears this
    # row from the inbox and cancels what is still waiting to be sent for it.
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the recipient cleared this row out of their own inbox - not a
    # delete, and the distinction is the reason the column exists. This row is
    # the dedup anchor (`insert_notification_if_new`), so deleting it is what
    # lets a retried producer write the same fact again: an alert somebody
    # dismissed would reappear on the next budget check. Dismissed, the row
    # stays, stops being returned by all three inbox read paths, and ages out
    # on the same retention sweep as everything else.
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "event_type IN ("
            "'budget_exceeded', 'approval_requested', 'run_completed', 'run_failed', "
            "'ingestion_completed', 'ingestion_failed', 'usage_report', "
            "'agent_usage_report', 'security_event', 'configuration_changed', "
            "'announcement', 'artifact_version_published', 'resource_shared', "
            "'budget_warning', 'mcp_server_down', 'mcp_server_recovered', "
            "'background_task_paused', 'eval_suite_failed', 'promotion_overridden', "
            "'shared_change_applied', 'workflow_notification', "
            "'artifact_owner_changed', 'artifact_share_requested', "
            "'capability_requested', 'suggestion', 'finding', 'improvement_finished', "
            "'eval_suite_reevaluated', 'eval_run_finished', 'case_generation_finished', "
            "'workflow_log_alert', 'mentioned', 'channel_binding_requested', 'channel_binding_decided', "
            "'content_reported', 'workflow_input_requested', 'table_cells_review', "
            "'memory_deadline_change')",
            name="ck_notifications_event_type",
        ),
        # The dedup guarantee (Decision 2): a retried trigger for the same fact,
        # addressed to the same person, is a no-op insert rather than a second
        # row - enforced by Postgres inside the same transaction, not a
        # separate, expiring cache.
        Index(
            "notifications_recipient_event_occurrence_idx",
            "recipient_user_id",
            "event_type",
            "occurrence_id",
            unique=True,
        ),
        # The paginated inbox: `WHERE recipient_user_id = : AND in_app_visible
        # ORDER BY created_at DESC, id DESC` - `id` breaks a tie `created_at`
        # alone cannot, since one transaction (a report flow writing several
        # recipients' rows together) can give more than one row the identical
        # timestamp. The partial `WHERE` keeps an email-only row
        # (in_app_visible=false) out of it entirely, since none of the three
        # inbox read paths ever return one - nor a dismissed one, for the same
        # reason: a row the recipient cleared is never listed again, so it has
        # no business in the index the listing walks.
        Index(
            "notifications_inbox_idx",
            "recipient_user_id",
            sa_text("created_at DESC"),
            sa_text("id DESC"),
            postgresql_where=sa_text("in_app_visible AND dismissed_at IS NULL"),
        ),
        # The unread-count badge: `WHERE recipient_user_id = : AND
        # in_app_visible AND read_at IS NULL AND dismissed_at IS NULL`. The same
        # gate-aware predicate the inbox and mark-all-read apply (Decision 7) -
        # none of the three may take a cheaper, gate-blind filter. A dismissed
        # row is excluded here too, so clearing the inbox clears the badge with
        # it rather than leaving a count pointing at nothing.
        Index(
            "notifications_unread_idx",
            "recipient_user_id",
            postgresql_where=sa_text("in_app_visible AND read_at IS NULL AND dismissed_at IS NULL"),
        ),
        # The retention sweep's own predicate (Decision 8, `notification_repo
        # .delete_expired`): `(read_at IS NOT NULL AND created_at < :read_cutoff)
        # OR created_at < :outer_cutoff`. Deliberately unscoped by recipient or
        # organization - the sweep is deployment-wide - so nothing above leads
        # with `created_at` the way this needs; without it, a daily sweep is a
        # full scan of the table it is trimming.
        Index("notifications_created_at_idx", "created_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<Notification(id={self.id}, event_type={self.event_type}, "
            f"recipient={self.recipient_user_id})>"
        )


# How long a *read* notification is kept, and the outer bound past which any
# row is dropped regardless of read state (#1598, Decision 8) - ahead of
# #1420, which does not exist yet; this is a bounded default rather than an
# integration with a per-organization mechanism this plan cannot predict.
# `announcements` is deliberately untouched by the sweep these constants
# bound: deleting the per-recipient rows a broadcast fanned out to does not
# delete the announcement itself, which is what `record_audit`'s
# `announcement_id` (Decision 5) keeps pointing at.
NOTIFICATION_READ_RETENTION_DAYS = 90
NOTIFICATION_OUTER_RETENTION_DAYS = 365
