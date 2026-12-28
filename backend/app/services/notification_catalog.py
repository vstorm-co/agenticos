"""Decision 1's event catalog: which events are mandatory, and how a reader's
current standing re-gates one at read time (#1598).

`docs/design/notification-center-plan.md` names this catalog as a table in
code, not a form an admin fills in - a developer adds a row when a new event
ships. This module is deliberately narrower than the full table the design
doc draws: it carries only what the write path and the inbox routes need
*now* (mandatory-ness, and the read-time content gate), not each event's
producer or default audience, which are decided at each producer's own call
site as later phases wire them in.
"""

import enum

from app.db.models.notification import NotificationEventType


class ContentGate(enum.Enum):
    """How a reader's *current* standing re-gates a row at read time (Decision 7).

    `NONE` needs no recheck beyond the tenant/recipient scoping every row gets.
    `DEGRADE` applies to `approval_requested` after room and project checks.
    An eligible recipient sees the notification,
    but its `context_url` is withheld from a reader who no longer holds
    `approvals:decide`, the same "here is the fact, without the link only a
    decider can use" the existing approval email already sends a non-decider.
    Every other value **excludes** the row outright for a reader who no longer
    holds it - there is no partial truth for "you are no longer an admin" or
    "you left the audience this was sent to".
    """

    # Coarse completion notices remain visible; persisted grade details require
    # their current dataset and skill access, including before delayed delivery.
    NONE = "none"
    DEGRADE = "degrade"
    ORG_ADMIN_OR_APP_ADMIN = "org_admin_or_app_admin"
    APP_ADMIN = "app_admin"
    RUNS_VIEW = "runs_view"
    COLLECTIONS_VIEW = "collections_view"
    ANNOUNCEMENT_AUDIENCE = "announcement_audience"
    ARTIFACTS_VIEW = "artifacts_view"
    WORKFLOWS_VIEW = "workflows_view"
    SHARED_MEMORY = "shared_memory"
    SHARED_CONVERSATION = "shared_conversation"
    CHANNELS_MANAGE = "channels_manage"
    MEMBERS_MANAGE = "members_manage"
    TABLES_VIEW = "tables_view"
    IMPROVEMENT_CRITERIA = "improvement_criteria"
    HOUSEKEEPING_RESOURCE = "housekeeping_resource"
    HOUSEKEEPING_DIGEST = "housekeeping_digest"


# Decision 1's "Content gated on" column, read by event type. A row with no
# gate here (`budget_exceeded`, `run_completed`, `run_failed`) needs no recheck
# beyond the tenant/membership check every row already gets from the read
# paths' own organization scoping.
CONTENT_GATE: dict[NotificationEventType, ContentGate] = {
    NotificationEventType.IMPROVEMENT_FINISHED: ContentGate.IMPROVEMENT_CRITERIA,
    NotificationEventType.RESOURCE_SHARED: ContentGate.SHARED_CONVERSATION,
    # Read only while the recipient can still open the chat it points into.
    NotificationEventType.MENTIONED: ContentGate.SHARED_CONVERSATION,
    NotificationEventType.APPROVAL_REQUESTED: ContentGate.DEGRADE,
    NotificationEventType.USAGE_REPORT: ContentGate.RUNS_VIEW,
    NotificationEventType.AGENT_USAGE_REPORT: ContentGate.RUNS_VIEW,
    NotificationEventType.INGESTION_COMPLETED: ContentGate.COLLECTIONS_VIEW,
    NotificationEventType.INGESTION_FAILED: ContentGate.COLLECTIONS_VIEW,
    NotificationEventType.SECURITY_EVENT: ContentGate.ORG_ADMIN_OR_APP_ADMIN,
    NotificationEventType.CONFIGURATION_CHANGED: ContentGate.APP_ADMIN,
    NotificationEventType.BACKGROUND_TASK_PAUSED: ContentGate.APP_ADMIN,
    NotificationEventType.ANNOUNCEMENT: ContentGate.ANNOUNCEMENT_AUDIENCE,
    # Names a page and who switched its owner, never what it shows: only someone
    # who may still open the page is shown the row.
    NotificationEventType.ARTIFACT_OWNER_CHANGED: ContentGate.ARTIFACTS_VIEW,
    # Names a page, who asked and what - never what the page reads: only someone who
    # may open the page is shown the row.
    NotificationEventType.ARTIFACT_SHARE_REQUESTED: ContentGate.ARTIFACTS_VIEW,
    NotificationEventType.ARTIFACT_VERSION_PUBLISHED: ContentGate.ARTIFACTS_VIEW,
    NotificationEventType.EVAL_SUITE_FAILED: ContentGate.RUNS_VIEW,
    NotificationEventType.EVAL_RUN_FINISHED: ContentGate.RUNS_VIEW,
    NotificationEventType.CASE_GENERATION_FINISHED: ContentGate.RUNS_VIEW,
    NotificationEventType.EVAL_SUITE_REEVALUATED: ContentGate.RUNS_VIEW,
    NotificationEventType.PROMOTION_OVERRIDDEN: ContentGate.RUNS_VIEW,
    # Names a workflow and how many of its log lines matched, never the lines: only
    # someone who may still view the workflow is shown the row.
    NotificationEventType.WORKFLOW_LOG_ALERT: ContentGate.WORKFLOWS_VIEW,
    # Names an agent and a bot, never a customer: only someone who may still decide the
    # request is shown the row. Its answer goes to the one who asked and needs no recheck.
    NotificationEventType.CHANNEL_BINDING_REQUESTED: ContentGate.CHANNELS_MANAGE,
    # Names a routine or a base and offers to keep it: only someone who may still act
    # on that resource, by housekeeping's own rule, is shown the row.
    NotificationEventType.HOUSEKEEPING_PAUSE_PLANNED: ContentGate.HOUSEKEEPING_RESOURCE,
    # Names resources, and for owners and admins the organization's part and amounts:
    # shown only while the reader still holds the standing it was written for.
    NotificationEventType.HOUSEKEEPING_DIGEST: ContentGate.HOUSEKEEPING_DIGEST,
    # Names a member and how long they have been away: only someone who may still review
    # them, by housekeeping's own rule, is shown the row.
    NotificationEventType.HOUSEKEEPING_MEMBER_INACTIVE: ContentGate.HOUSEKEEPING_RESOURCE,
    # Names who reported what kind of message, never the message: only someone who may
    # still decide reports is shown the row.
    NotificationEventType.CONTENT_REPORTED: ContentGate.MEMBERS_MANAGE,
    # Names a table and a column, never a cell: only someone who may still open the
    # table is shown the row.
    NotificationEventType.TABLE_CELLS_REVIEW: ContentGate.TABLES_VIEW,
    NotificationEventType.MEMORY_DEADLINE_CHANGE: ContentGate.SHARED_MEMORY,
}

# `security_event`, `configuration_changed` and `background_task_paused` bypass
# preference entirely on both channels (Decision 4) - the same shape the deployment already applies
# to the impersonation notice and the organization's own budget cap. The write
# helper also consults `services/rate_limit.py` before a write for one of
# these, keyed on `(actor_user_id, event_type)` (Decision 1's rate-limit note):
# an ordinary write access must not become an unmetered fan-out against every
# admin in an organization.
MANDATORY_EVENT_TYPES: frozenset[NotificationEventType] = frozenset(
    {
        NotificationEventType.SECURITY_EVENT,
        NotificationEventType.CONFIGURATION_CHANGED,
        # A kind of background job stopped until somebody resumes it: work is
        # piling up behind it, and nobody may have opted out of hearing so.
        NotificationEventType.BACKGROUND_TASK_PAUSED,
    }
)


def content_gate_for(event_type: NotificationEventType) -> ContentGate:
    return CONTENT_GATE.get(event_type, ContentGate.NONE)


def is_mandatory(event_type: NotificationEventType) -> bool:
    return event_type in MANDATORY_EVENT_TYPES
