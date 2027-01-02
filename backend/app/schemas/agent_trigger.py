"""Schemas for agent triggers - a schedule or an event that fires an agent."""

import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AwareDatetime,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    computed_field,
    field_validator,
    model_validator,
)

from app.core import event_prompt
from app.core.config import settings
from app.core.cron import cron_has_next
from app.db.models.agent_trigger import MIN_INTERVAL_SECONDS, EventSource, TriggerDeliveryStatus
from app.schemas.base import BaseSchema, TimestampSchema
from app.schemas.currency import MonetaryInputSchema
from app.schemas.local_target import LocalTarget
from app.schemas.routine_notifications import ExternalNotificationChannel
from app.schemas.routine_tool_keys import RoutineAccessMode

# The interval floor is a database CHECK (`ck_trigger_interval_floor`); this
# ceiling is input-only, and its job is a 422 rather than a 500. `interval_seconds`
# is stored in a PostgreSQL `integer`, so a larger value overflows the column, and
# on the way there `_next_fire` feeds it to `timedelta`, which raises `OverflowError`
# past its own limit. Capping at the column's own ceiling refuses both before a row
# is touched; a cadence longer than 68 years is a cron expression's job anyway.
MAX_INTERVAL_SECONDS = 2_147_483_647


TriggerPrompt = Annotated[
    str, StringConstraints(min_length=1, max_length=10000, strip_whitespace=True)
]


class TriggerPromptPreviewRequest(BaseSchema):
    # JSON object keys and sample strings are event data, including surrounding space.
    model_config = ConfigDict(str_strip_whitespace=False)

    prompt: TriggerPrompt
    sample: dict[str, JsonValue]


class TriggerPromptPreview(BaseSchema):
    model_config = ConfigDict(str_strip_whitespace=False)

    rendered_prompt: str


def valid_time_zone(value: str | None) -> str | None:
    """`value` if it names an IANA zone, for a schedule's `time_zone`."""
    if value is None:
        return None
    try:
        ZoneInfo(value)
    except ZoneInfoNotFoundError, ValueError:
        raise ValueError("Not an IANA time zone, such as Europe/Warsaw") from None
    return value


TriggerOverlapName = Literal["skip", "queue", "allow"]
"""`app.db.models.agent_trigger.TriggerOverlap`, as the API spells it."""

# GitHub's `issues` webhook actions, so a typo like `opnened` is a 422 rather
# than a filter stored to match nothing. From GitHub's webhook-events reference.
GithubIssueAction = Literal[
    "opened",
    "edited",
    "deleted",
    "transferred",
    "pinned",
    "unpinned",
    "closed",
    "reopened",
    "assigned",
    "unassigned",
    "labeled",
    "unlabeled",
    "locked",
    "unlocked",
    "milestoned",
    "demilestoned",
]

GithubEvent = Literal["issues", "pull_request", "issue_comment", "workflow_run", "release", "push"]
"""The GitHub webhooks a trigger can fire on - the `X-GitHub-Event` it accepts."""

# Each event's own actions, from GitHub's webhook-events reference. `push` has none:
# a push is the event.
_GITHUB_ACTIONS: dict[str, frozenset[str]] = {
    "issues": frozenset(GithubIssueAction.__args__),
    "pull_request": frozenset(
        {
            "opened",
            "ready_for_review",
            "review_requested",
            "reopened",
            "closed",
            "synchronize",
            "edited",
            "labeled",
            "assigned",
        }
    ),
    "issue_comment": frozenset({"created", "edited"}),
    "workflow_run": frozenset({"completed", "requested", "in_progress"}),
    "release": frozenset({"published", "released", "prereleased", "created"}),
    "push": frozenset(),
}

# What each event fires on when the filter names no action: a new issue, a pull
# request somebody should now look at, a new comment, a finished run, a release.
_DEFAULT_GITHUB_ACTIONS: dict[str, list[str]] = {
    "issues": ["opened"],
    "pull_request": ["opened", "ready_for_review", "review_requested"],
    "issue_comment": ["created"],
    "workflow_run": ["completed"],
    "release": ["published"],
}

GithubConclusion = Literal[
    "success",
    "failure",
    "cancelled",
    "timed_out",
    "action_required",
    "neutral",
    "skipped",
    "stale",
    "startup_failure",
]
"""A finished workflow run's `conclusion`, as GitHub spells it."""

GithubAuthors = Literal["members", "contributors", "anyone"]
"""Whose issues, pull requests and comments may fire a trigger.

`members` - the default - is an author GitHub calls the repository's `OWNER`,
`MEMBER` or `COLLABORATOR`. On a public repository anyone can open an issue, and
every one would otherwise be an agent run and a page of somebody's text in it.
`contributors` also admits `CONTRIBUTOR`; first-time contributors still need
`anyone`. Bot and connected-account exclusions apply to all three choices."""

# Where the filter's per-event fields belong, so one sent for another event is a
# 422 rather than a filter that silently never applies.
_GITHUB_FIELD_EVENTS: dict[str, frozenset[str]] = {
    "mention": frozenset({"issue_comment"}),
    "branches": frozenset({"pull_request", "workflow_run", "push"}),
    "conclusions": frozenset({"workflow_run"}),
}


class GithubTriggerConfig(BaseSchema):
    """The filter a GitHub event trigger applies to a delivered webhook.

    `event` is the webhook it fires on (the `X-GitHub-Event` header), `issues`
    unless it says otherwise; `actions` narrows which of that event's actions
    fire, defaulting to the one somebody would act on. `authors` chooses whose
    issues, pull requests and comments may fire (members by default), and a bot never
    fires a trigger except through a workflow run.

    `mention` is a phrase a comment has to contain (`@agent`), `branches` the
    branches a push, a workflow run or a pull request's base must be on, and
    `conclusions` the finished runs that fire - a failure, by default. Unknown
    keys, an action outside the event's vocabulary, and a field for another event
    are refused, so a mistyped filter is a 422, not one that never matches.
    """

    model_config = ConfigDict(extra="forbid")

    event: GithubEvent = "issues"
    actions: list[str] | None = None
    authors: GithubAuthors = "members"
    mention: str | None = Field(default=None, min_length=1, max_length=100)
    branches: list[str] | None = Field(default=None, min_length=1, max_length=20)
    conclusions: list[GithubConclusion] | None = Field(default=None, min_length=1)
    ignore_login: str | None = Field(
        default=None,
        max_length=100,
        description=(
            "A GitHub login whose own issues, pull requests and comments never fire "
            "this trigger - the connected account, so an agent acting through it "
            "cannot set itself off"
        ),
    )

    @model_validator(mode="after")
    def _fits_its_event(self) -> GithubTriggerConfig:
        allowed = _GITHUB_ACTIONS[self.event]
        if self.actions is None:
            self.actions = list(_DEFAULT_GITHUB_ACTIONS.get(self.event, []))
        elif not self.actions and allowed:
            raise ValueError(f"a {self.event} filter needs at least one action")
        elif self.actions and not allowed:
            raise ValueError(f"a {self.event} has no actions to filter on")
        else:
            unknown = sorted(set(self.actions) - allowed)
            if unknown:
                raise ValueError(f"not {self.event} actions: {', '.join(unknown)}")
        for field, events in _GITHUB_FIELD_EVENTS.items():
            if getattr(self, field) is not None and self.event not in events:
                raise ValueError(f"`{field}` does not apply to a {self.event} trigger")
        if self.event == "workflow_run" and self.conclusions is None:
            self.conclusions = ["failure"]
        return self


class GmailTriggerConfig(BaseSchema):
    """The filter a Gmail trigger applies to a message the poller read.

    All three are optional; absent, the trigger fires on every message that
    arrives in the connected mailbox. `label` is Gmail's own - `INBOX`,
    `IMPORTANT`, or a user label - which is how somebody narrows to a filtered
    slice of their mail without writing a substring for it. Unknown keys are
    refused for the same reason as the GitHub config.

    `authenticated_only` fires only on a message whose sender's domain vouched
    for it (DMARC, or DKIM for that domain - see `portals.mail_auth`). Unset, it
    follows `sender_contains`: a filter on who sent a message is a trust decision,
    and the `From` it reads is whatever the sender typed.
    """

    model_config = ConfigDict(extra="forbid")

    subject_contains: str | None = Field(default=None, max_length=255)
    sender_contains: str | None = Field(default=None, max_length=255)
    label: str | None = Field(default=None, max_length=128)
    authenticated_only: bool | None = None
    body_limit: int = Field(
        default=2000,
        strict=True,
        ge=1,
        le=20_000,
        description="Maximum characters of the polled message in the standard event context.",
        exclude_if=lambda limit: limit == 2000,
    )


class OutlookTriggerConfig(BaseSchema):
    """The filter an Outlook trigger applies, and the folder the poller reads for it.

    Unlike Gmail's history, which covers a whole mailbox, Microsoft Graph reports
    new messages one folder at a time - so `folder` and `mailbox` are not only a
    filter but *where the poller looks*. `folder` is a well-known name (`inbox`,
    `archive`, `junkemail`) or the display name of a top-level folder, which is
    where a mail rule files the slice somebody wants an agent to see. `mailbox` is
    a shared mailbox the connected account can read; absent, it is the account's
    own.

    The rest narrow what fires: substrings of the subject and sender,
    case-insensitive like Gmail's, and exact matches on what Outlook itself sets -
    attachments, importance, one of the message's categories. `authenticated_only`
    is Gmail's, with mail from inside the tenant counted as vouched for. Unknown
    keys are refused for the same reason as the GitHub config.
    """

    model_config = ConfigDict(extra="forbid")

    folder: str = Field(default="inbox", min_length=1, max_length=255)
    mailbox: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s/]+@[^@\s/]+$")
    subject_contains: str | None = Field(default=None, max_length=255)
    sender_contains: str | None = Field(default=None, max_length=255)
    has_attachments: bool | None = None
    importance: Literal["low", "normal", "high"] | None = None
    category: str | None = Field(default=None, max_length=255)
    authenticated_only: bool | None = None


class WebhookTriggerConfig(BaseSchema):
    """Signature verification for generic JSON webhooks; filtering is the sender's job.

    The default preserves the original relay signature and optional signed time.
    Raw-body HMAC modes use the named header and do not authenticate a timestamp.
    """

    model_config = ConfigDict(extra="forbid")
    signature_scheme: Literal["legacy", "hmac-sha256-hex", "hmac-sha256-base64"] = "legacy"
    signature_header: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def _signature_header_matches_scheme(self) -> WebhookTriggerConfig:
        if self.signature_scheme == "legacy":
            if self.signature_header is not None:
                raise ValueError("signature_header is only valid with a raw-body HMAC scheme")
        elif self.signature_header is None or not re.fullmatch(
            r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", self.signature_header
        ):
            raise ValueError("raw-body HMAC requires a valid signature_header")
        if self.signature_header is not None:
            self.signature_header = self.signature_header.lower()
        return self


class LinearTriggerConfig(BaseSchema):
    """Optional filters on Linear payload types and actions."""

    model_config = ConfigDict(extra="forbid")

    event_types: list[str] | None = Field(default=None, min_length=1, max_length=50)
    actions: list[str] | None = Field(default=None, min_length=1, max_length=50)


class HubspotTriggerConfig(BaseSchema):
    """Which HubSpot webhook events fire the trigger.

    HubSpot batches up to a hundred events into one delivery, so a delivery fires
    when any event in it passes. `subscription_types` are HubSpot's own names -
    `contact.creation`, `deal.propertyChange`, `ticket.creation` - matched exactly;
    `property_names` narrows a property change to the properties named. Either
    absent lets every value through: the app's subscriptions already chose what
    HubSpot sends.
    """

    model_config = ConfigDict(extra="forbid")

    subscription_types: list[str] | None = Field(default=None, min_length=1, max_length=50)
    property_names: list[str] | None = Field(default=None, min_length=1, max_length=50)


class ZendeskTriggerConfig(BaseSchema):
    """Which Zendesk events fire the trigger.

    A webhook subscribed to Zendesk events carries its event's `type` -
    `zen:event-type:ticket.created` and the like - and `event_types` matches it
    exactly. A webhook a Zendesk trigger or automation calls carries whatever JSON
    its admin wrote and no `type`, so it fires only a trigger that names none: the
    Zendesk rule already decided when to call.
    """

    model_config = ConfigDict(extra="forbid")

    event_types: list[str] | None = Field(default=None, min_length=1, max_length=50)


# Every `EventSource` value, for the API's schema.
EventSourceName = Literal[
    "slack",
    "teams",
    "google_sheets",
    "imap_mail",
    "odoo",
    "github",
    "gmail",
    "google_calendar",
    "google_drive",
    "hubspot",
    "linear",
    "microsoft_files",
    "outlook",
    "outlook_calendar",
    "webhook",
    "zendesk",
]

FileChange = Literal["any", "created", "modified"]

# A Drive folder link carries its id after `/folders/`; the id alone is accepted too.
_DRIVE_FOLDER_LINK = re.compile(r"/folders/([A-Za-z0-9_-]+)")


class GoogleDriveTriggerConfig(BaseSchema):
    """Which Google Drive files fire the trigger.

    Drive reports changes for the whole account, so these only narrow. `folder_id`
    is the folder a file sits directly in - its id, or the folder's link, from
    which the id is taken. `change` picks new files, changed ones or both; a file
    kept being edited fires at most once in half an hour (`portals._files`). The
    account's own changes are skipped unless `include_own_changes`: an agent
    writing through the same account would otherwise fire itself.
    """

    model_config = ConfigDict(extra="forbid")

    folder_id: str | None = Field(default=None, max_length=512)
    name_contains: str | None = Field(default=None, max_length=255)
    change: FileChange = "any"
    include_own_changes: bool = False

    @field_validator("folder_id")
    @classmethod
    def _folder_id_from_a_link(cls, value: str | None) -> str | None:
        if value is None:
            return None
        found = _DRIVE_FOLDER_LINK.search(value)
        return found.group(1) if found else value


class MicrosoftFilesTriggerConfig(BaseSchema):
    """Which OneDrive or SharePoint files fire the trigger, and where the poller looks.

    Like Outlook's folder, `site_url` is *where*: absent, the connected account's
    own OneDrive; a SharePoint site's address (`https://contoso.sharepoint.com/
    sites/Finance`), that site's document library. `folder_path` narrows to a
    folder inside it and everything under it (`Invoices/2026`). The rest as
    Google Drive's.
    """

    model_config = ConfigDict(extra="forbid")

    site_url: str | None = Field(
        default=None, max_length=512, pattern=r"^https://[A-Za-z0-9.-]+\.sharepoint\.com(/[^?#]*)?$"
    )
    folder_path: str | None = Field(default=None, max_length=512)
    name_contains: str | None = Field(default=None, max_length=255)
    change: FileChange = "any"
    include_own_changes: bool = False


class CalendarTriggerConfig(BaseSchema):
    """When before a meeting the trigger fires, and which meetings.

    For Outlook and Google calendars alike. Only a meeting with somebody else on
    it fires - an appointment with yourself is not one to prepare for - and one
    you declined or that was cancelled never does. `minutes_before` is the lead,
    5 to 120 minutes; `external_only` keeps the meetings with somebody from
    outside the account's own domain; the substrings narrow by subject and by
    attendee address.
    """

    model_config = ConfigDict(extra="forbid")

    minutes_before: int = Field(default=15, ge=5, le=120)
    external_only: bool = False
    subject_contains: str | None = Field(default=None, max_length=255)
    attendee_contains: str | None = Field(default=None, max_length=255)


def webhook_url(event_source: str, trigger_id: UUID) -> str:
    """The public address an event trigger's provider posts to.

    One builder for the URL handed out and the URL HubSpot's signature is checked
    against: the two must be the same string, byte for byte.
    """
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    return f"{base}/api/v1/webhooks/triggers/{event_source}/{trigger_id}"


class IntegrationMessageTriggerConfig(BaseSchema):
    channels: list[str] = Field(
        default_factory=list, max_length=20, description="Conversation IDs to poll."
    )
    contains: str | None = Field(default=None, max_length=255)
    mentions_only: bool = False
    direct_only: bool = False


class SheetsRowTriggerConfig(BaseSchema):
    spreadsheet_id: str = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9_-]+$")
    sheet_name: str = Field(
        default="Sheet1", min_length=1, max_length=100, pattern=r"^[^\r\n\x00]+$"
    )


class OdooTriggerConfig(BaseSchema):
    product_id: Literal[
        "odoo_contacts",
        "odoo_crm",
        "odoo_sales",
        "odoo_accounting",
        "odoo_inventory",
        "odoo_projects",
    ]


# Read from a connected account rather than posted to - no webhook, no secret.
_POLLED_SOURCES = frozenset(
    {
        EventSource.GMAIL.value,
        EventSource.SLACK.value,
        EventSource.TEAMS.value,
        EventSource.GOOGLE_SHEETS.value,
        EventSource.IMAP_MAIL.value,
        EventSource.ODOO.value,
        EventSource.GOOGLE_CALENDAR.value,
        EventSource.GOOGLE_DRIVE.value,
        EventSource.MICROSOFT_FILES.value,
        EventSource.OUTLOOK.value,
        EventSource.OUTLOOK_CALENDAR.value,
    }
)

_EVENT_CONFIG_MODELS: dict[str, type[BaseSchema]] = {
    EventSource.GITHUB.value: GithubTriggerConfig,
    EventSource.GMAIL.value: GmailTriggerConfig,
    EventSource.SLACK.value: IntegrationMessageTriggerConfig,
    EventSource.TEAMS.value: IntegrationMessageTriggerConfig,
    EventSource.IMAP_MAIL.value: IntegrationMessageTriggerConfig,
    EventSource.ODOO.value: OdooTriggerConfig,
    EventSource.GOOGLE_SHEETS.value: SheetsRowTriggerConfig,
    EventSource.GOOGLE_CALENDAR.value: CalendarTriggerConfig,
    EventSource.GOOGLE_DRIVE.value: GoogleDriveTriggerConfig,
    EventSource.HUBSPOT.value: HubspotTriggerConfig,
    EventSource.LINEAR.value: LinearTriggerConfig,
    EventSource.MICROSOFT_FILES.value: MicrosoftFilesTriggerConfig,
    EventSource.OUTLOOK_CALENDAR.value: CalendarTriggerConfig,
    EventSource.OUTLOOK.value: OutlookTriggerConfig,
    EventSource.WEBHOOK.value: WebhookTriggerConfig,
    EventSource.ZENDESK.value: ZendeskTriggerConfig,
}


class TriggerCreate(MonetaryInputSchema):
    """A new trigger for the agent named in the path - a schedule or an event.

    `trigger_type` defaults to `schedule`, which is one of two cadences:
    `interval` ("every N seconds") or `cron` (a crontab read in `time_zone`), the
    expression parsed here so an unschedulable one is a 422 naming the field, not
    a fire that never comes. An `event` trigger instead names an `event_source`
    (`github`, `hubspot`, `zendesk`, or the catch-all `webhook`), an optional
    per-source `event_config` filter, and the `event_secret` its inbound webhook
    is signed with - for HubSpot the app's client secret, for Zendesk the
    webhook's signing secret. The secret is sealed by the service and never
    stored or returned in the clear.
    """

    project_id: UUID | None = Field(
        default=None,
        description="Explicit project workspace for this routine; fixed for its lifetime",
    )

    max_failures: int | None = Field(
        default=3,
        ge=1,
        le=20,
        description="Pause after this many consecutive unsuccessful executions; null disables this limit. Waiting and delivery failures do not count.",
    )

    is_active: bool = Field(
        default=True, description="Create paused while configuring device consent."
    )
    review_before_activation: bool = Field(
        default=False,
        description=(
            "Save paused, with the access review (GET and PUT .../access) required before "
            "the first activation. Otherwise the routine's sources and the tools its "
            "creator may let run are reviewed as it is created."
        ),
    )
    prompt: TriggerPrompt
    event_prompt_template: bool = Field(
        default=False,
        description="Opt into inline {{ field.path }} references for matched event deliveries.",
    )
    source_id: UUID | None = None
    # An optional human title; null lists the trigger by its agent's name instead.
    name: str | None = Field(default=None, max_length=120)
    trigger_type: Literal["schedule", "event"] = "schedule"
    environment_id: UUID | None = None
    pinned_version_id: UUID | None = Field(
        default=None,
        description="Run this immutable published version; null follows the environment. "
        "A version and a named environment cannot both be selected.",
    )
    teams_conversation_id: UUID | None = Field(
        default=None,
        description=(
            "Also post each fire's answer to this Teams channel or group chat - one "
            "of GET /channels/teams-conversations. Null posts nowhere (#1985)"
        ),
    )
    monthly_budget_usd: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=38,
        decimal_places=6,
        description=(
            "What this routine's runs may cost in a calendar month. Once spent its fires are "
            "skipped - it shows as paused for its budget - and it starts again on the first. "
            "Narrows the agent's and the organization's limits; never lifts them (#2575)"
        ),
    )
    chat_mode: Literal["per_run", "shared"] = Field(
        default="shared",
        description="A private editable chat for each execution, or one read-only shared history whose creator may fork an answer.",
    )
    result_mode: Literal["report", "inbox"] = Field(
        default="report",
        description="Legacy delivery compatibility: report permits answer_to delivery; inbox retains only the run log. In both modes, findings are published explicitly through publish_inbox_finding MCP, never parsed from the final answer.",
    )
    answer_to: Literal["run_log", "primary", "conversation"] = Field(
        default="primary",
        description=(
            "Where each fire's answer goes to the person, beside the run log that always "
            "records it: `primary` is their own conversation with this agent, `conversation` "
            "is one of their chats or rooms (`delivery_conversation_id`), `run_log` only the log "
            "(#2575)"
        ),
    )
    notification_channels: list[ExternalNotificationChannel] | None = Field(
        default=None, max_length=9
    )
    delivery_conversation_id: UUID | None = Field(
        default=None,
        description="With `answer_to` = `conversation`: one of the caller's own chats, or a room they are in",
    )
    ends_at: AwareDatetime | None = Field(
        default=None,
        description="A schedule stops by itself at this instant; null runs until stopped (#2575)",
    )
    runs_as_creator: bool = Field(
        default=True,
        description=(
            "Fire as the person who made the trigger: their memory and their own "
            "MCP connections, as in their own chat. Only that person may turn it "
            "on, for themselves; an event trigger reads memory but never writes it, "
            "and conversation search stays closed either way (#2027)"
        ),
    )
    local_target: LocalTarget | None = Field(
        default=None,
        description=(
            "Work in a folder on the creator's own computer, through their desktop "
            "app, instead of the agent's sandbox: the folder and the mode they "
            "granted there. Only with runs_as_creator, set by the creator (#2305)"
        ),
    )

    # Schedule fields.
    schedule_kind: Literal["interval", "cron"] = "interval"
    interval_seconds: int | None = Field(
        default=None, ge=MIN_INTERVAL_SECONDS, le=MAX_INTERVAL_SECONDS
    )
    cron_expression: str | None = Field(default=None, max_length=255)
    time_zone: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "The IANA zone a cron schedule is read in, e.g. Europe/Warsaw. Omitted on "
            "create, the person's own zone - UTC for an account that names none"
        ),
    )

    @field_validator("time_zone")
    @classmethod
    def _a_zone_that_exists(cls, value: str | None) -> str | None:
        """Refused here rather than at a fire, where a typo would read every time wrong."""
        return valid_time_zone(value)

    overlap: TriggerOverlapName | None = Field(
        default=None,
        description=(
            "What a due schedule does while its previous fire is still running: "
            "`skip` lets the occurrence pass, `queue` fires once the run ends, "
            "`allow` fires on top of it. Schedules only; `skip` when omitted"
        ),
    )

    # Event fields.
    event_source: EventSourceName | None = None
    event_config: dict[str, Any] | None = None
    event_secret: str | None = Field(default=None, min_length=16, max_length=255)

    # Portal preset path. When `portal_key`/`preset_key` are given, the service
    # resolves the preset for its `event_source` and mints the signing secret, so
    # the caller sends neither `event_source` nor `event_secret` - only which
    # portal and preset, the connected account whose token registers the webhook,
    # and the target (which repository) it points at. An `event_config` *is*
    # allowed here: it is the caller's per-source filter, merged over the preset's
    # defaults and validated server-side against the source the catalog resolves.
    portal_key: str | None = Field(default=None, max_length=64)
    preset_key: str | None = Field(default=None, max_length=64)
    connection_id: UUID | None = Field(
        default=None,
        description="Connected account ID; required for native integration portal triggers.",
    )
    target: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def _shape(self) -> TriggerCreate:
        """Exactly the fields the chosen kind needs, and nothing from the other.

        The database CHECK (`ck_trigger_shape`) says the same thing about the
        columns, but a request that trips it comes back as an unreadable
        IntegrityError; caught here it is a 422 naming the field that is wrong.
        Two things the CHECK cannot judge are settled here as well: a cron
        expression is only parseable by croniter, and an event's `event_config` is
        normalised against its source's typed filter so an unknown key is refused
        rather than stored to match nothing.
        """
        if self.trigger_type == "schedule":
            self._reject_event_fields()
            self._validate_schedule()
        else:
            self._reject_schedule_fields()
            self._validate_event()
            if self.event_prompt_template:
                event_prompt.parse_references(self.prompt)
        return self

    def _validate_schedule(self) -> None:
        if self.schedule_kind == "interval":
            if self.interval_seconds is None:
                raise ValueError("interval_seconds is required for an interval schedule")
            if self.cron_expression is not None:
                raise ValueError("cron_expression is not valid for an interval schedule")
        else:
            if self.cron_expression is None:
                raise ValueError("cron_expression is required for a cron schedule")
            if self.interval_seconds is not None:
                raise ValueError("interval_seconds is not valid for a cron schedule")
            if not cron_has_next(self.cron_expression):
                raise ValueError(
                    "cron_expression is not a valid crontab expression that ever fires"
                )

    def _validate_event(self) -> None:
        # The preset path fills `event_source` and mints the secret from the
        # catalog, so those two are refused here; an `event_config` is allowed as
        # the caller's filter override and left for the service to merge and
        # validate against the source, which is unknown here until the catalog is
        # read. So its shape is checked here and the rest left to the service.
        if self.source_id is not None:
            if (
                self.portal_key is not None
                or self.preset_key is not None
                or self.event_secret is not None
            ):
                raise ValueError(
                    "source_id cannot be combined with a portal preset or event_secret"
                )
            if self.connection_id is not None or self.target is not None:
                raise ValueError("source_id uses manual provider setup, not a connection or target")
            return
        if self.portal_key is not None or self.preset_key is not None:
            if self.portal_key is None or self.preset_key is None:
                raise ValueError("portal_key and preset_key must be given together")
            if self.event_source is not None or self.event_secret is not None:
                raise ValueError("event_source and event_secret come from the preset")
            return
        if self.event_source is None:
            raise ValueError("event_source is required for an event trigger")
        # A polled source has no webhook and no secret - the raw path *is* the
        # webhook path, so accepting a mailbox here would validate a shape the
        # database CHECK then refuses as a 500. It is created from its portal.
        if self.event_source in _POLLED_SOURCES:
            raise ValueError(
                f"{self.event_source} triggers are created from their portal, not a raw webhook"
            )
        if self.event_secret is None:
            raise ValueError("event_secret is required for an event trigger")
        # Normalise the filter through its source's typed model: fills defaults
        # (a GitHub trigger with no actions fires on issue creation) and refuses
        # an unknown key. `model_validate({})` cannot fail for any source.
        config_model = _EVENT_CONFIG_MODELS[self.event_source]
        self.event_config = config_model.model_validate(self.event_config or {}).model_dump(
            exclude_defaults=self.event_source == EventSource.WEBHOOK.value
        )

    def _reject_event_fields(self) -> None:
        if self.event_prompt_template:
            raise ValueError("event_prompt_template is only valid for event triggers")
        if self.source_id is not None:
            raise ValueError("source_id is only valid for event triggers")
        if self.event_source is not None:
            raise ValueError("event_source is not valid for a schedule")
        if self.event_secret is not None:
            raise ValueError("event_secret is not valid for a schedule")
        if self.event_config is not None:
            raise ValueError("event_config is not valid for a schedule")
        if self.portal_key is not None or self.preset_key is not None:
            raise ValueError("a portal preset is not valid for a schedule")
        if self.connection_id is not None:
            raise ValueError("connection_id is not valid for a schedule")
        if self.target is not None:
            raise ValueError("target is not valid for a schedule")

    def _reject_schedule_fields(self) -> None:
        if self.overlap is not None:
            raise ValueError("overlap is not valid for an event trigger")
        if self.interval_seconds is not None:
            raise ValueError("interval_seconds is not valid for an event trigger")
        if self.cron_expression is not None:
            raise ValueError("cron_expression is not valid for an event trigger")


_UPDATE_NOT_NULLABLE = (
    "prompt",
    "event_prompt_template",
    "is_active",
    "runs_as_creator",
    "overlap",
    "answer_to",
    "chat_mode",
    "result_mode",
)


class TriggerUpdate(MonetaryInputSchema):
    """Pause, resume, retime, rename, or reword a trigger. All fields optional.

    A schedule's cadence can change in place: a new interval, a new cron, or a
    switch between the two (`schedule_kind` with its cadence field). The service
    resolves the pair, re-validates a cron and recomputes the next fire, so the
    columns the shape CHECK depends on stay consistent. An event trigger's *filter*
    can change in place too: `event_config` is re-validated against the source's
    typed model, so refiltering which issue actions fire is an edit rather than a
    delete-and-recreate. A routine using a reusable event source may select
    another one; it pauses until its creator reviews and resumes it. A dedicated
    event trigger cannot switch sources. A trigger's *type* is fixed, so a
    cadence field on an event, or an `event_config` on a schedule, is refused.

    `None` means "not sent" for every field except `environment_id`, `name` and
    `teams_conversation_id`, whose null is the deliberate "back to the default" -
    the default environment, the agent's own name, posting nowhere. `prompt` and `is_active` map to NOT NULL columns, so an
    *explicit* null for one is refused here as a 422 rather than reaching the row
    as a 500 IntegrityError - the `exclude_unset` dump cannot tell a sent null from
    an unsent one, so the field must. `interval_seconds` is *not* in that set: the
    column is nullable (an event trigger and a cron schedule both leave it null),
    and an explicit null on an interval edit is already a clean refusal from the
    service's `_resolve_cadence`, which names the field rather than letting the
    shape CHECK 500.
    """

    max_failures: int | None = Field(
        default=None,
        ge=1,
        le=20,
        description="Pause after this many consecutive unsuccessful executions; null disables this limit. Waiting and delivery failures do not count.",
    )

    prompt: TriggerPrompt | None = None
    event_prompt_template: bool | None = None
    source_id: UUID | None = None
    name: str | None = Field(default=None, max_length=120)
    schedule_kind: Literal["interval", "cron"] | None = None
    interval_seconds: int | None = Field(
        default=None, ge=MIN_INTERVAL_SECONDS, le=MAX_INTERVAL_SECONDS
    )
    cron_expression: str | None = Field(default=None, max_length=255)
    time_zone: str | None = Field(
        default=None, max_length=64, description="The zone a cron schedule is read in"
    )

    @field_validator("time_zone")
    @classmethod
    def _a_zone_that_exists(cls, value: str | None) -> str | None:
        """Refused here rather than at a fire, where a typo would read every time wrong."""
        return valid_time_zone(value)

    overlap: TriggerOverlapName | None = Field(
        default=None, description="A schedule's overlap policy; see `TriggerCreate.overlap`"
    )
    is_active: bool | None = None
    environment_id: UUID | None = None
    pinned_version_id: UUID | None = Field(
        default=None,
        description="Run this immutable published version; null follows the environment. "
        "A version and a named environment cannot both be selected.",
    )
    teams_conversation_id: UUID | None = Field(
        default=None,
        description=(
            "Also post each fire's answer to this Teams channel or group chat - one "
            "of GET /channels/teams-conversations. Null posts nowhere (#1985)"
        ),
    )
    monthly_budget_usd: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=38,
        decimal_places=6,
        description="This routine's own monthly limit; null removes it",
    )
    chat_mode: Literal["per_run", "shared"] | None = None
    result_mode: Literal["report", "inbox"] | None = None
    answer_to: Literal["run_log", "primary", "conversation"] | None = Field(
        default=None, description="Where each fire's answer goes; see `TriggerCreate.answer_to`"
    )
    notification_channels: list[ExternalNotificationChannel] | None = Field(
        default=None, max_length=9
    )
    delivery_conversation_id: UUID | None = Field(
        default=None,
        description="With `answer_to` = `conversation`: one of the caller's own chats, or a room they are in; null clears it",
    )
    ends_at: AwareDatetime | None = Field(
        default=None, description="When a schedule stops by itself; null runs until stopped"
    )
    runs_as_creator: bool | None = Field(
        default=None,
        description=(
            "Turn acting as the creator on or off. Only the creator may turn it on; "
            "anyone else's change to the prompt, environment, filter or Teams "
            "destination turns it off"
        ),
    )
    local_target: LocalTarget | None = Field(
        default=None,
        description=(
            "Work in a folder on the creator's own computer, through their desktop "
            "app, instead of the agent's sandbox: the folder and the mode they "
            "granted there, or null for the sandbox. Only the creator may set one, "
            "and turning runs_as_creator off clears it (#2305)"
        ),
    )
    # An event trigger's filter. Re-validated against its source's typed model in
    # the service (which owns `event_source`), so an unknown key is refused there
    # rather than stored to match nothing; a schedule has no filter and one sent
    # for it is refused. The source and the secret are not editable here.
    event_config: dict[str, Any] | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_explicit_null(cls, data: Any) -> Any:
        """Refuse an explicit null for a field that maps to a NOT NULL column.

        Read on the raw input, not the resolved value, so it fires only for a key
        that is *present and null* - the one thing `exclude_unset` cannot later
        tell apart from an omitted field. `environment_id` is absent on purpose:
        its null is the deliberate "back to the default".
        """
        if isinstance(data, dict):
            for field in _UPDATE_NOT_NULLABLE:
                if field in data and data[field] is None:
                    raise ValueError(f"{field} cannot be set to null")
        return data


GithubFilterReason = Literal[
    "event",
    "action",
    "bot",
    "ignored_login",
    "author",
    "draft",
    "branch",
    "mention",
    "conclusion",
    "not_branch",
]


class GithubFilteredEvent(BaseSchema):
    """The latest retained sample of verified GitHub rejections, without event content."""

    received_at: datetime
    recorded_at: datetime | None = Field(default=None, exclude=True)
    reason: GithubFilterReason
    authors: GithubAuthors


class TriggerFilteredEventRead(BaseSchema):
    last_event: GithubFilteredEvent | None = None


ActivationOutcome = Literal["ok", "failed", "skipped", "open"]


class TriggerRead(BaseSchema, TimestampSchema):
    monetary_terms: dict[str, JsonValue] = Field(default_factory=dict)

    one_shot: bool = False

    project_id: UUID | None = None
    max_failures: int | None = Field(
        default=3,
        ge=1,
        le=20,
        description="Pause after this many consecutive unsuccessful executions; null disables this limit. Waiting and delivery failures do not count.",
    )
    consecutive_failures: int = 0
    auto_stopped_at: datetime | None = None
    id: UUID
    agent_id: UUID
    # Set only on the org-wide listing, where a row is shown away from its agent
    # and needs to name it; the per-agent list leaves it unset (the agent is the
    # page). The service fills all three from the listing query's join onto
    # agents - the avatar pair so the row can draw the same face every other
    # surface draws, not just the name.
    agent_name: str | None = None
    # The handle, because it is what the generated face is drawn from: an
    # agent's picture has to be the same picture here as on its own page, and
    # the id this row already carries is not what draws it.
    agent_slug: str | None = None
    agent_has_avatar: bool = False
    agent_avatar_color: int | None = None
    # Whether *this caller* may edit, delete or run-now this trigger - the same
    # creator-or-`agents:edit` rule the service's `_owned` enforces, resolved per
    # row and per agent so a control the caller cannot use is not rendered rather
    # than rendered and then 403'd. Defaults false: a surface that does not set it
    # (a raw model_validate) hides the controls, which is the safe direction.
    can_manage: bool = False
    recent_outcomes: list[ActivationOutcome] = Field(
        default_factory=list,
        description="How the latest activations ended, oldest first: `skipped` never ran "
        "or was cancelled, `open` still runs or waits for a person. Filled in listings.",
    )
    # The trigger's own title, or null to fall back to the agent's name.
    name: str | None = None
    created_by_user_id: UUID | None = None
    created_by_name: str | None = Field(
        default=None,
        description="On a list: whose routine this is, by name or, without one, by email address. "
        "Without `members:view`, set only on the caller's own.",
    )
    created_by_left: bool = Field(
        default=False,
        description="On a list: whoever created this is no longer in the organization. "
        "Always false without `members:view`.",
    )
    setup_required: bool = False
    setup_issues: list[str] = Field(default_factory=list)
    is_active: bool
    environment_id: UUID | None = None
    pinned_version_id: UUID | None = Field(
        default=None,
        description="Run this immutable published version; null follows the environment. "
        "A version and a named environment cannot both be selected.",
    )
    teams_conversation_id: UUID | None = None
    access_mode: RoutineAccessMode | None = Field(
        default=None,
        description="`trust_agent` when the routine follows its agent without review; null before setup",
    )
    chat_mode: Literal["per_run", "shared"] = "shared"
    result_mode: Literal["report", "inbox"] = "report"
    answer_to: Literal["run_log", "primary", "conversation"] = "run_log"
    notification_channels: list[ExternalNotificationChannel] | None = Field(
        default=None, max_length=9
    )
    delivery_conversation_id: UUID | None = None
    ends_at: datetime | None = None
    monthly_budget_usd: Decimal | None = None
    spent_this_month: Decimal | None = None
    """What this routine's runs cost this month; set only where `monthly_budget_usd` is."""
    paused_for_budget: bool = False
    """Its month's budget is spent, so fires are skipped until the first."""
    runs_as_creator: bool = False
    local_target: LocalTarget | None = None
    waiting_device_count: int = 0
    waiting_device_since: datetime | None = None
    trigger_type: Literal["schedule", "event"]
    schedule_kind: Literal["interval", "cron"]
    interval_seconds: int | None = None
    cron_expression: str | None = None
    time_zone: str | None = None
    overlap: TriggerOverlapName = "skip"
    event_source: EventSourceName | None = None
    event_config: dict[str, Any] = Field(default_factory=dict)
    prompt: str
    event_prompt_template: bool = False
    source_id: UUID | None = None
    # Null on an event trigger, which has no scheduled next fire.
    next_fire_at: datetime | None = None
    last_fired_at: datetime | None = None
    last_delivery_status: TriggerDeliveryStatus | None = None
    last_run_id: UUID | None = None
    conversation_id: UUID | None = None
    # The portal lineage, when this trigger came from a preset. `delivery_mode` is
    # `auto_webhook` when the platform registered the hook and `manual` when the
    # user pastes the URL below; every event trigger carries one - a raw event
    # trigger is `manual`, since nobody registered a hook for it - and only a
    # schedule leaves it null. `portal_key` is null on a schedule and on a raw
    # event trigger, which came from no preset.
    portal_key: str | None = None
    delivery_mode: Literal["auto_webhook", "manual", "polling"] | None = None
    connection_id: UUID | None = None
    # The target the webhook was registered against (a `owner/repo`), so a listing
    # can read "New issue in acme/repo" rather than just the source. Null on a
    # schedule, a manual trigger, or an auto one with no target chosen.
    provider_target: str | None = None

    @computed_field  # type: ignore[prop-decorator]  - pydantic reads the property
    @property
    def webhook_url(self) -> str | None:
        """Where an event trigger's provider must deliver, or null for a schedule.

        The full URL the caller pastes into GitHub or a relay, built on the
        deployment's one public address - `PUBLIC_BASE_URL`, the same setting
        channel webhooks, embeds and OAuth callbacks are built from. It is *not*
        derived from the browser's origin: the webhook is served by the API host
        (`api.<domain>`), which is a different origin from the dashboard, so a
        client that prepended its own origin would hand the provider a URL that
        404s. The secret that authenticates a delivery is never part of it.

        **Null for a polled source too.** Nothing POSTs to a Gmail trigger - the
        door refuses a delivery naming one - so a URL here is an address that
        answers nothing, and the client showed it as "add this webhook URL to your
        provider" for a provider there is nothing to add it to (#1068).
        """
        if self.trigger_type != "event" or self.event_source is None:
            return None
        if self.source_id is not None:
            return None  # The source editor supplies its permission-checked live URL.
        if self.delivery_mode == "polling":
            return None
        return webhook_url(self.event_source, self.id)


class TriggerDispatchRead(TriggerRead):
    """Accepted manual fire, identified through its queued activation."""

    activation_id: UUID
    job_id: UUID | None


class TriggerActivationRead(BaseSchema):
    state: Literal["pending", "recorded", "not_started"]


class TriggerCreateRead(TriggerRead):
    """The create response - a `TriggerRead` that may carry the secret once.

    A preset mints the signing secret server-side, and for a `manual`-delivery
    portal (the platform did not register the webhook itself) the person setting
    it up needs that secret to sign their relay's deliveries. It is returned here
    exactly once, on create, and never again: `TriggerRead` - what every read and
    the listing serialize - has no such field, so a secret sealed in the vault is
    never re-exposed. Null on a schedule, on an auto-registered trigger (the
    platform holds the secret), and on a raw trigger (the caller chose it and
    already knows it).
    """

    reveal_secret: str | None = None


class TriggerList(BaseSchema):
    items: list[TriggerRead]
    total: int


TriggerAttemptStatus = Literal["blocked", "failed"]
TriggerAttemptStage = Literal["source_review", "preparation"]
TriggerAttemptReason = Literal[
    "platform_identity_required",
    "source_review_required",
    "agent_unavailable",
    "preparation_failed",
    "previous_run_active",
]


class TriggerAttemptRead(BaseSchema):
    """A safely redacted failure before an agent run existed; never a billed run."""

    id: UUID
    activation_id: UUID
    status: TriggerAttemptStatus
    stage: TriggerAttemptStage
    reason: TriggerAttemptReason
    occurred_at: datetime


class TriggerAttemptList(BaseSchema):
    items: list[TriggerAttemptRead]
    total: int


class TriggerFireResult(BaseSchema):
    """Worker processing is separate from successful execution by an agent."""

    outcome: Literal["processed", "blocked", "failed"]
    attempt_id: UUID | None = None
