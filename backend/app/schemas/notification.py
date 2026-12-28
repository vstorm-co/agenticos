"""Schemas for the notification inbox (#1598)."""

from datetime import datetime
from typing import Any, Literal, NotRequired, TypedDict
from uuid import UUID

from pydantic import Field, TypeAdapter, ValidationError

from app.core.currency import ReportingQuote
from app.db.models.notification import Notification, NotificationChannel, NotificationEventType
from app.db.models.notification_delivery import NotificationDelivery
from app.schemas.base import BaseSchema
from app.schemas.improvement import NextStepBlocked


class NotificationAgent(BaseSchema):
    """The agent a notification is about, as much as the bell needs to draw its face."""

    id: UUID
    slug: str
    name: str
    has_avatar: bool = False
    avatar_color: int | None = None


def _agent_of(context: dict[str, Any] | None) -> NotificationAgent | None:
    """The agent a row's render context names, or `None` for one about no agent.

    Rows written before the face was kept carry only the name, and draw the
    icon for their kind instead.
    """
    if not context or "agent_id" not in context:
        return None
    try:
        return NotificationAgent(
            id=context["agent_id"],
            slug=context.get("agent_slug", ""),
            name=context.get("agent_name", ""),
            has_avatar=bool(context.get("agent_has_avatar")),
            avatar_color=context.get("agent_avatar_color"),
        )
    except ValidationError:
        return None


class MovedCriterion(TypedDict):
    """A criterion an improvement's selected attempt moved, when no whole question flipped."""

    scorer: NotRequired[str]
    name: str
    display_name: NotRequired[str]
    """A label qualified against the full result before the notification was shortened."""
    graded: int
    before: int
    after: int
    direction: Literal["better", "worse"]


class CriterionSources(BaseSchema):
    """Sources to recheck before exposing a persisted criterion-bearing notification."""

    dataset_id: UUID
    skill_ids: list[UUID] = Field(max_length=200)


class NotificationOutcome(BaseSchema):
    """How a finished session, test or question writing ended, as codes the console words."""

    status: str
    reason: str | None = None
    next_step_blocked: NextStepBlocked | None = Field(
        default=None, description="Why an improvement's next step cannot be taken, when it cannot"
    )
    criteria: list[MovedCriterion] = Field(
        default_factory=list,
        description="The criteria an improvement's selected attempt moved with no question flipped",
    )


_CRITERIA = TypeAdapter(list[MovedCriterion])
_OUTCOME_EVENTS = {
    NotificationEventType.IMPROVEMENT_FINISHED.value,
    NotificationEventType.EVAL_RUN_FINISHED.value,
    NotificationEventType.CASE_GENERATION_FINISHED.value,
}


def _outcome_of(notification: Notification) -> NotificationOutcome | None:
    context = notification.render_context or {}
    if notification.event_type not in _OUTCOME_EVENTS or not isinstance(context.get("status"), str):
        return None
    reason = context.get("reason")
    try:
        blocked = NextStepBlocked.model_validate(context.get("next_step_blocked"))
    except ValidationError:
        blocked = None
    try:
        criteria = _CRITERIA.validate_python(context.get("criteria") or [])
    except ValidationError:
        criteria = []
    return NotificationOutcome(
        status=context["status"],
        reason=reason if isinstance(reason, str) else None,
        next_step_blocked=blocked,
        criteria=criteria,
    )


# What the console may word itself, per kind: named fields of `render_context` and
# nothing else, since the rest of it holds links, ids and email-only copy.
_PARAMS: dict[str, tuple[str, ...]] = {
    NotificationEventType.APPROVAL_REQUESTED.value: ("agent_name",),
    NotificationEventType.BUDGET_EXCEEDED.value: ("agent_name", "scope", "limit_usd", "spent_usd"),
    NotificationEventType.BUDGET_WARNING.value: ("group_name", "share", "limit"),
    # A workflow step's own notices share the kind and carry no `approval_title`.
    NotificationEventType.WORKFLOW_NOTIFICATION.value: ("approval_title",),
    # A step's approval; a question its agent asked is worded by `workflow_question`.
    NotificationEventType.WORKFLOW_INPUT_REQUESTED.value: ("approval_title",),
}


# Named when the row has them, and the row is worded without them otherwise.
_OPTIONAL_PARAMS: dict[str, tuple[str, ...]] = {
    NotificationEventType.BUDGET_EXCEEDED.value: ("subject",),
    # A call an agent in a workflow's step parked on names the workflow (#3938).
    NotificationEventType.APPROVAL_REQUESTED.value: ("workflow_name",),
}


# A row whose `render_context` names its `wording` is worded by it, whatever its kind:
# several kinds are written in more than one sentence. Required values, then optional ones.
_WORDINGS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "run_completed": (("agent_name",), ()),
    "routine_finished": (("routine_name",), ("excerpt",)),
    "answered_while_away": (("agent_name",), ()),
    "answer_failed": (("agent_name", "error"), ()),
    "workflow_finished": (("workflow_name",), ()),
    "workflow_failed": (("workflow_name", "status"), ()),
    "run_failed": (("agent_name",), ("error",)),
    "routine_budget_paused": (("routine_kind", "limit", "spent"), ("routine_name",)),
    "routine_moved_with_agent": (("actor_name", "agent_name", "routine_name", "moved"), ()),
    "routine_blocked": (("routine_detail",), ("routine_name", "failures", "partial_reason")),
    "routine_access_expanded": (("sources",), ("routine_name",)),
    "capability_requested": (
        ("requester_name", "capability_name", "agent_name", "reason"),
        (),
    ),
    "suggestions_ready": (("count",), ()),
    "briefing": (("count",), ()),
    "morning": ((), ("findings", "finished", "waiting", "problems", "learned")),
    "briefing_needs_model": ((), ()),
    "ingestion_failed": (("filename", "error_message"), ()),
    "sync_completed": (
        ("collection_name", "ingested", "updated", "skipped", "removed", "failed"),
        (),
    ),
    "sync_failed": (("collection_name", "error"), ()),
    "artifact_version_published": (("artifact_title", "version"), ()),
    "artifact_owner_given": (("by_name", "title"), ()),
    "artifact_owner_taken": (("by_name", "title", "new_owner_name"), ()),
    "resource_owner_given": (("by_name", "resource_kind", "resource_name"), ("paused",)),
    "resource_owner_taken": (
        ("by_name", "resource_kind", "resource_name", "new_owner_name"),
        (),
    ),
    "resource_shared": (("resource_name", "group_name"), ()),
    "conversation_shared": (("shared_by",), ("conversation_title",)),
    "mentioned": (("mentioned_by",), ("conversation_title", "excerpt")),
    "comment_mentioned": (("mentioned_by", "record_title"), ("excerpt",)),
    "table_cells_review": (("table_name", "column_label", "count"), ()),
    "mcp_server_down": (("server_name",), ()),
    "housekeeping_pause_planned": (
        ("resource_kind", "resource_name", "days", "due_on"),
        ("resolved",),
    ),
    "housekeeping_pause_done": (("resource_kind", "resource_name"), ()),
    "housekeeping_pause_called_off": (("resource_kind", "resource_name", "reason"), ()),
    "housekeeping_pause_failed": (("resource_kind", "resource_name"), ()),
    "housekeeping_digest": (("org_name", "count"), ("saving",)),
    "housekeeping_member_inactive": (("member_name", "days"), ("owned",)),
    "housekeeping_digest_org": (("org_name", "count"), ("saving",)),
    "mcp_server_recovered": (("server_name",), ()),
    "eval_suite_reevaluated": (("suite_name", "agent_name", "previous_verdict", "status"), ()),
    "eval_suite_failed": (
        ("suite_name", "agent_name", "status", "reasons"),
        ("version", "cases", "more_cases"),
    ),
    "promotion_overridden": (
        ("version", "agent_name", "environment_name", "suite_names", "reason"),
        (),
    ),
    "shared_change_applied": (("kind", "agent_name"), ("name",)),
    "security_event": (("action",), ()),
    "background_task_paused": (("kind", "reason"), ("organization_name",)),
    "configuration_changed": ((), ("actor_name", "fields")),
    "usage_report": (("org_name",), ()),
    "agent_usage_report": (("agent_name",), ()),
    "workflow_log_alert": (("rule_name", "count", "workflow_name", "window_minutes"), ()),
    "api_key_revocation_warning": (("key_name", "days", "revoke_on"), ("resolved",)),
    "api_key_revocation_called_off": (("key_name", "reason"), ()),
    "api_key_revoked": (("key_name", "days"), ()),
    "api_key_revoke_failed": (("key_name",), ()),
    "workflow_question": (("agent_name", "workflow_name"), ()),
    "coalesced": (("coalesced",), ()),
}


def _plain(value: object) -> bool:
    return isinstance(value, str | int) and not isinstance(value, bool)


def _worded(context: dict[str, Any]) -> dict[str, str] | None:
    wording = context.get("wording")
    if not isinstance(wording, str) or wording not in _WORDINGS:
        return None
    required, optional = _WORDINGS[wording]
    if any(not _plain(context.get(key)) for key in required):
        return None
    present = [key for key in (*required, *optional) if _plain(context.get(key))]
    return {"wording": wording, **{key: str(context[key]) for key in present}}


def _params_of(notification: Notification) -> dict[str, str] | None:
    context = notification.render_context or {}
    if "wording" in context:
        return None
    keys = _PARAMS.get(notification.event_type)
    if keys is None or any(not isinstance(context.get(key), str | int) for key in keys):
        return None
    # An approval asked through a chat by somebody unverified says so in English
    # only; its wording is not one the console has. One parked in a workflow's
    # step is worded with the workflow's name instead.
    if context.get("asked_by") and not context.get("workflow_name"):
        return None
    optional = _OPTIONAL_PARAMS.get(notification.event_type, ())
    present = [key for key in optional if isinstance(context.get(key), str | int)]
    return {key: str(context[key]) for key in (*keys, *present)}


class NotificationRead(BaseSchema):
    """One inbox row - `render_context` itself never leaves the service layer."""

    id: UUID
    event_type: str
    summary: str
    context_url: str | None = None
    read_at: datetime | None = None
    created_at: datetime
    agent: NotificationAgent | None = Field(
        default=None,
        description="The agent the row is about, for its face; null for a row about none.",
    )
    outcome: NotificationOutcome | None = Field(
        default=None,
        description="For a finished improvement, test or question writing: how it ended, "
        "so the console can word it in the reader's language.",
    )
    outcome_id: UUID | None = Field(
        default=None,
        description="The shared outcome this row is a delivery of; settling it clears every one.",
    )
    params: dict[str, str] | None = Field(
        default=None,
        description="Legacy approval and budget sentence values. Null for versioned wording, "
        "missing values, and readers served another summary; never links or ids.",
    )

    reporting_quote: ReportingQuote | None = Field(
        default=None,
        description="The reporting quote retained when a monetary notice was created; null for legacy USD notices.",
    )

    wording_params: dict[str, str] | None = Field(
        default=None,
        description="Versioned sentence values for the current console. Kept separate from "
        "legacy params so older consoles fall back to the stored summary.",
    )

    @classmethod
    def from_row(
        cls,
        notification: Notification,
        *,
        strip_context_url: bool,
        summary_override: str | None = None,
        wording_override: dict[str, str] | None = None,
    ) -> NotificationRead:
        """Decision 7's degrade shape: the row is never rewritten, only what a
        reader without current `approvals:decide` is served from it changes -
        its `context_url` withheld, and its `summary` replaced with the same
        fact-only wording the email channel already sends that reader."""
        return cls(
            id=notification.id,
            event_type=notification.event_type,
            summary=summary_override or notification.summary,
            context_url=None if strip_context_url else notification.context_url,
            read_at=notification.read_at,
            created_at=notification.created_at,
            agent=_agent_of(notification.render_context),
            outcome=_outcome_of(notification),
            outcome_id=notification.outcome_id,
            params=None if summary_override else _params_of(notification),
            wording_params=wording_override
            or (None if summary_override else _worded(notification.render_context or {})),
            reporting_quote=None
            if summary_override
            else (notification.render_context or {}).get("reporting_quote"),
        )


class NotificationList(BaseSchema):
    items: list[NotificationRead]
    next_cursor: str | None = None


class UnreadCountRead(BaseSchema):
    """How many unread rows the caller can see.

    `approximate` is true when the scan behind the count stopped on its own
    bound with rows still behind it: the count is a floor rather than a total.
    Without it, a capped answer and an exact one are the same number (#1761).
    """

    count: int
    approximate: bool = False


class MarkAllReadResult(BaseSchema):
    """How many rows one "mark all read" marked, and where to carry on from.

    `marked` is what this request changed, not what it looked at, so two
    overlapping sweeps cannot both claim the same rows.

    `remaining` is true when the sweep ran out of scan rather than out of
    inbox, so a caller that treats `marked` as "the inbox is now clear" would
    hide the button that finishes the job. `next_cursor` is what finishes it:
    pass it back and the next sweep starts past the window this one covered,
    which is what gets a caller past a run of rows the read-time gate hides -
    those are never marked on their behalf, because the gate reads current
    permissions and a restored role would find them already read.
    """

    marked: int
    remaining: bool = False
    next_cursor: str | None = None


class ClearInboxResult(BaseSchema):
    """How many rows one "clear" actually took out of the inbox.

    A number rather than a 204, and for the reason `MarkAllReadResult` carries
    one: the sweep is capped, so a caller has to be able to tell an emptied
    inbox from a truncated one and ask again.
    """

    cleared: int


class FailedDeliveryRead(BaseSchema):
    """One terminally failed delivery - the operational view, app-admin only.

    Never `render_context`: this is a diagnostic list of what did not send,
    not a way to read a notification's content out from under its recipient.
    """

    id: UUID
    notification_id: UUID
    event_type: str
    recipient_user_id: UUID
    channel: str
    attempts: int
    last_error: str | None = None
    created_at: datetime

    wording_params: dict[str, str] | None = Field(
        default=None,
        description="Versioned sentence values for the current console. Kept separate from "
        "legacy params so older consoles fall back to the stored summary.",
    )

    @classmethod
    def from_row(
        cls, delivery: NotificationDelivery, notification: Notification
    ) -> FailedDeliveryRead:
        return cls(
            id=delivery.id,
            notification_id=notification.id,
            event_type=notification.event_type,
            recipient_user_id=notification.recipient_user_id,
            channel=delivery.channel,
            attempts=delivery.attempts,
            last_error=delivery.last_error,
            created_at=delivery.created_at,
        )


class FailedDeliveryList(BaseSchema):
    items: list[FailedDeliveryRead]
    total: int


class NotificationPreferenceRead(BaseSchema):
    """One `(event_type, channel)` pair's current value (Decision 4).

    Only the pairs `NotificationCenterService`'s own `_TOGGLABLE_PAIRS`
    covers ever appear here - a mandatory event type or one of the four
    legacy-column pairs is never listed, because there is no preference to
    show.
    """

    event_type: str
    channel: str
    enabled: bool


class NotificationPreferenceList(BaseSchema):
    items: list[NotificationPreferenceRead]


class NotificationPreferenceUpdate(BaseSchema):
    event_type: NotificationEventType
    channel: NotificationChannel
    enabled: bool


class NotificationPreferenceBatchUpdate(BaseSchema):
    items: list[NotificationPreferenceUpdate] = Field(min_length=1, max_length=500)
