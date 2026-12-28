"""Housekeeping thresholds, findings, keeps and snoozes as the API speaks them.

Thresholds are stored as a sparse JSON object on the organization: a type nobody
changed has no key and reads as its default here, so a type added later needs no
migration and an organization that never opened the settings follows the
defaults as they move.
"""

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

THRESHOLD_DAYS_MIN = 7
THRESHOLD_DAYS_MAX = 730
DELETE_AFTER_DAYS_MIN = 90
DELETE_AFTER_DAYS_MAX = 1095
MEMBER_INACTIVE_DAYS_MIN = 14
MEMBER_INACTIVE_DAYS_MAX = 365
MEMBER_REMOVAL_KEY = "member_removal"
MEMBER_REMOVAL_DAYS_MIN = 30
MEMBER_REMOVAL_DAYS_MAX = 730
MEMBER_REMOVAL_DEFAULT = 90
AUTO_REVOKE_DAYS_MIN = 30
AUTO_REVOKE_DAYS_MAX = 365
AUTO_REVOKE_KEY = "key_auto_revoke_policy"
AUTO_REVOKE_DEFAULT = 90

HousekeepingResourceType = Literal[
    "agent",
    "workflow",
    "routine",
    "watch",
    "knowledge_base",
    "skill",
    "skill_fork",
    "mcp_connection",
    "channel_bot",
    "api_key",
    "secret",
    "eval_suite",
    "model_profile",
    "member",
]
"""The resources the engine can show a finding about and record a Keep on; a member is
addressed by their membership's id."""

EstateResourceType = Literal[
    "agent", "routine", "workflow", "knowledge_base", "skill", "mcp_connection", "api_key"
]
"""What a member's review lists: the kinds an administrator may wind down for them."""

EstateAction = Literal["archive", "pause", "revoke", "transfer"]

WindDownAction = Literal["archive", "unarchive", "pause", "resume", "revoke", "transfer"]
"""What a review may do to one item: an estate action, or the inverse that undoes it."""

UsageResourceType = Literal[
    "agent",
    "workflow",
    "routine",
    "watch",
    "knowledge_base",
    "skill",
    "mcp_connection",
    "channel_bot",
    "eval_suite",
]
"""The resources with a Usage card; a fork's use is shown on its skill's page."""

KeepReason = Literal["seasonal", "used_outside_platform", "other"]
KeepDuration = Literal["3m", "6m", "never"]
SnoozeDuration = Literal["1w", "1m"]


class HousekeepingRule(BaseModel):
    """One suggestion type: whether it is raised, and after how many days."""

    enabled: bool
    days: int


class HousekeepingSwitch(BaseModel):
    """A suggestion type with no threshold of its own: only whether it is raised."""

    enabled: bool


class HousekeepingSettingsRead(BaseModel):
    """Every suggestion type, each resolved against its default."""

    enabled: bool = True
    """Housekeeping as a whole; off, nothing is judged, suggested, paused or revoked."""
    routine_unread: HousekeepingRule
    routine_paused: HousekeepingRule
    agent: HousekeepingRule
    workflow: HousekeepingRule
    knowledge_base: HousekeepingRule
    skill: HousekeepingRule
    mcp_connection: HousekeepingRule
    channel_bot: HousekeepingRule
    model_profile: HousekeepingRule
    """A model profile nothing has used, this long after it was created → suggest deleting."""
    api_access_unused: HousekeepingRule
    api_access_never_used: HousekeepingRule
    vault_key: HousekeepingRule
    """A vault key nothing refers to, this long after it was created → suggest deleting."""
    delete_after_archived: HousekeepingRule
    """Archived this long → suggest deleting; its bounds are wider than the others'."""
    member_inactive: HousekeepingRule
    """A member who has not acted here themselves this long → suggest reviewing what they own."""
    member_removal: HousekeepingRule
    """Off unless switched on: a reviewed member inactive this long may also be removed here."""
    routine_cadence: HousekeepingSwitch
    """A routine that fires much more often than its output is read."""
    routine_unchanged: HousekeepingSwitch
    """A routine whose last runs all answered the same."""
    kb_sync_cadence: HousekeepingSwitch
    """A knowledge base synced on a schedule more often than it is searched."""
    kb_noop_sync: HousekeepingSwitch
    """A knowledge base whose scheduled syncs nearly all change nothing."""
    key_auto_revoke_policy: HousekeepingRule
    """A security policy, off unless switched on: revoke keys unused this long, after a warning."""
    eval_schedule_unchanged: HousekeepingSwitch
    """A scheduled eval suite whose runs nearly all check nothing that changed."""
    agent_expensive_model: HousekeepingSwitch
    """A rarely used agent on one of the organization's most expensive models."""
    auto_pause: HousekeepingSwitch
    """Pause an unread routine or an unsearched base's syncs a week after warning; off by default."""


DEFAULT_DAYS: dict[str, int] = {
    "routine_unread": 30,
    "routine_paused": 30,
    "agent": 60,
    "workflow": 60,
    "knowledge_base": 60,
    "skill": 60,
    "mcp_connection": 60,
    "channel_bot": 60,
    "model_profile": 30,
    "api_access_unused": 90,
    "api_access_never_used": 30,
    "vault_key": 30,
    "delete_after_archived": 180,
    "member_inactive": 30,
}


SWITCH_KEYS: tuple[str, ...] = (
    "routine_cadence",
    "routine_unchanged",
    "kb_sync_cadence",
    "kb_noop_sync",
    "eval_schedule_unchanged",
    "agent_expensive_model",
)
"""Suggestion types fixed by their own pattern, which an organization only switches on or off."""


def day_bounds(key: str) -> tuple[int, int]:
    """The smallest and largest threshold a type accepts."""
    if key == "delete_after_archived":
        return DELETE_AFTER_DAYS_MIN, DELETE_AFTER_DAYS_MAX
    if key == AUTO_REVOKE_KEY:
        return AUTO_REVOKE_DAYS_MIN, AUTO_REVOKE_DAYS_MAX
    if key == "member_inactive":
        return MEMBER_INACTIVE_DAYS_MIN, MEMBER_INACTIVE_DAYS_MAX
    if key == MEMBER_REMOVAL_KEY:
        return MEMBER_REMOVAL_DAYS_MIN, MEMBER_REMOVAL_DAYS_MAX
    return THRESHOLD_DAYS_MIN, THRESHOLD_DAYS_MAX


def resolve_settings(stored: Mapping[str, JsonValue] | None) -> HousekeepingSettingsRead:
    """The stored overrides laid over the defaults.

    A key this version does not know is ignored, and a stored value outside the
    current bounds falls back to the default rather than refusing to load.
    """
    stored = stored or {}
    resolved: dict[str, HousekeepingRule] = {}
    defaults = {key: (True, days) for key, days in DEFAULT_DAYS.items()}
    defaults[AUTO_REVOKE_KEY] = (False, AUTO_REVOKE_DEFAULT)
    defaults[MEMBER_REMOVAL_KEY] = (False, MEMBER_REMOVAL_DEFAULT)
    for key, (default_enabled, default_days) in defaults.items():
        rule = HousekeepingRule(enabled=default_enabled, days=default_days)
        override = stored.get(key)
        if isinstance(override, dict):
            enabled = override.get("enabled")
            if isinstance(enabled, bool):
                rule.enabled = enabled
            days = override.get("days")
            low, high = day_bounds(key)
            if isinstance(days, int) and not isinstance(days, bool) and low <= days <= high:
                rule.days = days
        resolved[key] = rule
    switches: dict[str, HousekeepingSwitch] = {}
    for key in SWITCH_KEYS:
        override = stored.get(key)
        enabled = override.get("enabled") if isinstance(override, dict) else None
        switches[key] = HousekeepingSwitch(enabled=enabled if isinstance(enabled, bool) else True)
    auto_pause = stored.get("auto_pause")
    enabled = auto_pause.get("enabled") if isinstance(auto_pause, dict) else None
    switches["auto_pause"] = HousekeepingSwitch(enabled=enabled is True)
    master = stored.get("enabled")
    return HousekeepingSettingsRead.model_validate(
        {"enabled": master if isinstance(master, bool) else True, **resolved, **switches}
    )


class _RuleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    days: int | None = Field(default=None, ge=THRESHOLD_DAYS_MIN, le=THRESHOLD_DAYS_MAX)


class _DeleteAfterUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    days: int | None = Field(default=None, ge=DELETE_AFTER_DAYS_MIN, le=DELETE_AFTER_DAYS_MAX)


class _AutoRevokeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    days: int | None = Field(default=None, ge=AUTO_REVOKE_DAYS_MIN, le=AUTO_REVOKE_DAYS_MAX)


class _MemberInactiveUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    days: int | None = Field(default=None, ge=MEMBER_INACTIVE_DAYS_MIN, le=MEMBER_INACTIVE_DAYS_MAX)


class _MemberRemovalUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    days: int | None = Field(default=None, ge=MEMBER_REMOVAL_DAYS_MIN, le=MEMBER_REMOVAL_DAYS_MAX)


class _SwitchUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None


class HousekeepingSettingsUpdate(BaseModel):
    """The types to change; a type or a field left out keeps its current value."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    routine_unread: _RuleUpdate | None = None
    routine_paused: _RuleUpdate | None = None
    agent: _RuleUpdate | None = None
    workflow: _RuleUpdate | None = None
    knowledge_base: _RuleUpdate | None = None
    skill: _RuleUpdate | None = None
    mcp_connection: _RuleUpdate | None = None
    channel_bot: _RuleUpdate | None = None
    model_profile: _RuleUpdate | None = None
    api_access_unused: _RuleUpdate | None = None
    api_access_never_used: _RuleUpdate | None = None
    vault_key: _RuleUpdate | None = None
    delete_after_archived: _DeleteAfterUpdate | None = None
    member_inactive: _MemberInactiveUpdate | None = None
    member_removal: _MemberRemovalUpdate | None = None
    routine_cadence: _SwitchUpdate | None = None
    routine_unchanged: _SwitchUpdate | None = None
    kb_sync_cadence: _SwitchUpdate | None = None
    kb_noop_sync: _SwitchUpdate | None = None
    key_auto_revoke_policy: _AutoRevokeUpdate | None = None
    eval_schedule_unchanged: _SwitchUpdate | None = None
    agent_expensive_model: _SwitchUpdate | None = None
    auto_pause: _SwitchUpdate | None = None


PlannedActionKind = Literal["pause", "revoke"]


class HousekeepingPlanned(BaseModel):
    """An automatic action housekeeping announced on a resource and has not carried out yet.

    A pause comes from the auto-pause policy, a revocation from the unused API key
    policy. Keeping the resource stops either; Remind me later does not.
    """

    kind: PlannedActionKind
    warned_at: datetime
    due_at: datetime


class HousekeepingOwner(BaseModel):
    """Who a resource belongs to. `name` is their full name, none when they never gave one;
    never an email."""

    user_id: UUID
    name: str | None


class HousekeepingIdentity(BaseModel):
    """What the console draws a resource with; only the fields of its own type are set.

    An agent's avatar, a routine's schedule, whether a routine or a watch is switched
    on, a watch's cadence, a bot's platform, a model's provider, an MCP server's
    address and catalog entry, a workflow's icon or an MCP server's catalog mark, the
    connectors a knowledge base syncs from (none for uploads alone) and an API key's
    prefix.
    """

    slug: str | None = None
    has_avatar: bool | None = None
    avatar_color: int | None = None
    schedule_kind: str | None = None
    interval_seconds: int | None = None
    cron_expression: str | None = None
    time_zone: str | None = None
    active: bool | None = None
    cadence_minutes: int | None = None
    platform: str | None = None
    provider: str | None = None
    server_url: str | None = None
    catalog_key: str | None = None
    icon: str | None = None
    source_types: list[str] | None = None
    prefix: str | None = None


class HousekeepingFindingRead(BaseModel):
    """One suggestion as the caller may see it.

    `estimated_monthly_usd` and any amount in `params` are left out for a caller
    who may not see spending.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    resource_type: str
    resource_id: UUID
    resource_name: str
    """The resource's name, or empty for a routine nobody named."""
    parent_id: UUID | None = None
    """The agent a routine, a watch or an eval suite belongs to, or a fork's skill."""
    rule: str
    reason_key: str
    params: dict[str, JsonValue]
    estimated_monthly_usd: Decimal | None
    personal: bool
    """Shown to this person alone: the resource is theirs, not the organization's."""
    evidence_as_of: datetime
    first_seen_at: datetime
    snoozed_until: datetime | None = None
    planned_action: HousekeepingPlanned | None = None
    """What housekeeping will do to the resource by itself, and when, unless somebody acts."""
    owner: HousekeepingOwner | None = None
    """Who the resource belongs to; none for one the organization holds, like a bot."""
    identity: HousekeepingIdentity = Field(default_factory=HousekeepingIdentity)


class HousekeepingFindingList(BaseModel):
    items: list[HousekeepingFindingRead]
    total: int
    as_of: datetime | None
    """Up to when usage was aggregated; null before the first aggregation."""
    enabled: bool = True
    """False while the organization has housekeeping switched off; nothing is listed then."""


class HousekeepingSummaryItem(BaseModel):
    resource_type: str
    count: int
    oldest_since: datetime
    newest_since: datetime
    """When the most recent of these findings was first raised; moves only with a new one."""
    estimated_monthly_usd: Decimal | None
    """Null for a caller who may not see spending, and when no finding of the type names one."""
    estimated_monthly_reported: Decimal | None = None
    """The same saving in the organization's reporting currency, each resource's part
    converted and rounded to the cent before they are added, as the console shows them.
    Null where `estimated_monthly_usd` is, and when the reporting quote has no rate."""


class HousekeepingSummary(BaseModel):
    """Resources with open findings the caller sees, per resource type, snoozed ones left out."""

    items: list[HousekeepingSummaryItem]
    as_of: datetime | None
    money_visible: bool
    enabled: bool = True
    """False while the organization has housekeeping switched off; nothing is counted then."""


class HousekeepingWeek(BaseModel):
    week_start: date
    """The Monday the week starts on, in the caller's own time zone."""
    count: int
    """Resources with an open finding at the end of the week; for this week, now."""
    estimated_monthly_usd: Decimal | None
    """Null for a caller who may not see spending, and when no finding then names one."""
    estimated_monthly_reported: Decimal | None = None
    """The same saving in the reporting currency, added up as `HousekeepingSummaryItem` does."""


class HousekeepingWeeklySeries(BaseModel):
    """What the caller had to review at the end of each of the last eight weeks, oldest first."""

    weeks: list[HousekeepingWeek]
    money_visible: bool


class HousekeepingKeepCreate(BaseModel):
    resource_type: HousekeepingResourceType
    resource_id: UUID
    reason: KeepReason
    note: str | None = Field(default=None, max_length=500)
    duration: KeepDuration


class HousekeepingKeepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    resource_type: str
    resource_id: UUID
    reason: str
    note: str | None
    expires_at: datetime | None
    created_at: datetime
    decided_by_user_id: UUID | None
    # Filled only where a keep is read back on a resource or a list; never an email.
    decided_by_name: str | None = None
    resource_name: str = ""
    parent_id: UUID | None = None
    owner: HousekeepingOwner | None = None
    identity: HousekeepingIdentity = Field(default_factory=HousekeepingIdentity)
    pause_returns_on: datetime | None = None
    """When the pause this keep called off comes back if the keep is withdrawn; None when none would."""


class HousekeepingKeepList(BaseModel):
    items: list[HousekeepingKeepRead]


class HousekeepingMuteRead(BaseModel):
    """A resource the caller chose never to be reminded about."""

    resource_type: str
    resource_id: UUID
    resource_name: str
    muted_at: datetime
    parent_id: UUID | None = None
    owner: HousekeepingOwner | None = None
    identity: HousekeepingIdentity = Field(default_factory=HousekeepingIdentity)


class HousekeepingMuteList(BaseModel):
    items: list[HousekeepingMuteRead]


HousekeepingHistoryKind = Literal[
    "resolved",
    "settings_updated",
    "kept",
    "keep_withdrawn",
    "keep_expired",
    "paused_by_policy",
    "revoked_by_policy",
    "pause_called_off",
    "archived",
    "deleted",
    "paused",
    "deactivated",
    "revoked",
    "changed",
    "restored",
    "resumed",
    "pause_planned",
    "pause_replanned",
    "revocation_planned",
    "revocation_withdrawn",
    "pause_failed",
    "revoke_failed",
    "muted",
    "unmuted",
    "snoozed",
    "unsnoozed",
    "wound_down",
    "member_removed",
]


class HousekeepingChange(BaseModel):
    """What a person changed on a resource that may settle its suggestions, for History.

    Attributes:
        what: Which part changed, a key History words: `sync_schedule`, `sync_source`,
            `source_removed`, `schedule`, `routine`, `paused`, `resumed`, `model`,
            `published`, `deployed`.
        before: The value it had, where the change has one.
        after: The value it has now.
    """

    model_config = ConfigDict(frozen=True)

    what: str
    before: JsonValue = None
    after: JsonValue = None


class HousekeepingSettingChange(BaseModel):
    """One setting a settings change moved, for History.

    Attributes:
        setting: The suggestion type, or `enabled` for housekeeping as a whole.
        value: Which of its values moved: whether it is on, or its threshold in days.
        before: The value it had, resolved against its default.
        after: The value it has now.
    """

    model_config = ConfigDict(frozen=True)

    setting: str
    value: Literal["enabled", "days"]
    before: bool | int
    after: bool | int


def setting_changes(
    before: HousekeepingSettingsRead, after: HousekeepingSettingsRead
) -> list[HousekeepingSettingChange]:
    """Every value that differs between two resolved settings, master switch first."""
    changes: list[HousekeepingSettingChange] = []
    if before.enabled != after.enabled:
        changes.append(
            HousekeepingSettingChange(
                setting="enabled", value="enabled", before=before.enabled, after=after.enabled
            )
        )
    for setting in [name for name in HousekeepingSettingsRead.model_fields if name != "enabled"]:
        old, new = getattr(before, setting), getattr(after, setting)
        for value in ("enabled", "days"):
            was, now = getattr(old, value, None), getattr(new, value, None)
            if was is not None and now is not None and was != now:
                changes.append(
                    HousekeepingSettingChange(setting=setting, value=value, before=was, after=now)
                )
    return changes


class HousekeepingVia(BaseModel):
    """What a person acted through, when it was not themselves at the console.

    Attributes:
        kind: An organization API key, an in-app assistant such as the Architect, an AI
            client connected over OAuth, a routine running as its creator, an
            environment's automatic promotion of the version they published, removing
            the key's holder from the organization, or the holder leaving it.
        label: The key's prefix, the assistant's name or the routine's name; none for
            an AI client, or a routine that is gone.
    """

    kind: Literal[
        "api_key", "assistant", "ai_client", "routine", "promotion", "member_removed", "member_left"
    ]
    label: str | None = None


class HousekeepingHistoryItem(BaseModel):
    """One thing done about housekeeping: a decision, the policy acting, or an action on a
    resource while housekeeping suggested something about it.

    Attributes:
        actor_user_id: Who did it; `None` when the policy did it on its own.
        actor_name: Their name, never an email.
        via: What they acted through, when it was not themselves at the console.
        system: Nobody acted and housekeeping did not write it either: a command run on
            the server, or a change made for a person who was not named.
        resource_name: As the resource is named now, or as the entry recorded it if it is gone.
        reason: Why: a keep's reason, why a pause was called off, or the suggestion's reason;
            `pause_planned` or `paused_by_housekeeping` when a pause, not a suggestion, was open.
        days: How long the resource had gone unused, where the entry says.
        params: The suggestion's own figures, which its reason is worded with; for
            `pause_planned`, the `due_at` it was planned for.
        fields: For a settings change, which settings changed.
        due_at: For a planned pause or revocation, when it was to happen.
        until: For a keep, or one that ran out, when it was set to end; for a
            suggestion put off for later, when it comes back.
        stopped: For an archived agent, how many of each kind the archive switched off with it.
        settings: For a settings change, each value it moved, before and after; empty for
            an entry recorded before values were.
        change: For a change that settled a suggestion, which part changed.
        before: What that part was, where the change has a value.
        after: What it is now.
        suggested_again_at: For a change that settled a suggestion, when a later pass
            raised the same suggestion on the resource again, if one has.
    """

    id: UUID
    at: datetime
    kind: HousekeepingHistoryKind
    actor_user_id: UUID | None
    actor_name: str | None = None
    via: HousekeepingVia | None = None
    system: bool = False
    resource_type: str | None = None
    resource_id: UUID | None = None
    resource_name: str | None = None
    reason: str | None = None
    days: int | None = None
    params: dict[str, JsonValue] = Field(default_factory=dict)
    fields: list[str] = Field(default_factory=list)
    due_at: datetime | None = None
    until: datetime | None = None
    stopped: dict[str, int] = Field(default_factory=dict)
    settings: list[HousekeepingSettingChange] = Field(default_factory=list)
    change: str | None = None
    before: JsonValue = None
    after: JsonValue = None
    suggested_again_at: datetime | None = None


class HousekeepingHistoryList(BaseModel):
    items: list[HousekeepingHistoryItem]
    total: int


class HousekeepingSnoozeCreate(BaseModel):
    duration: SnoozeDuration


class HousekeepingSnoozeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    finding_id: UUID
    until: datetime


PlannedActionResourceType = Literal["routine", "knowledge_base", "api_key"]


class HousekeepingPlannedActionRead(BaseModel):
    """A pause or a revocation the housekeeping policy announced.

    A pause is pending until `done_at`, and from then in effect until somebody
    switches the resource back on, which the next nightly pass notices.
    `source_ids` are the scheduled sources a knowledge base's pause switched off.
    A revocation is listed only while pending: once done, the key is revoked.
    """

    id: UUID
    kind: PlannedActionKind = "pause"
    resource_type: str
    resource_id: UUID
    warned_at: datetime
    due_at: datetime
    done_at: datetime | None
    source_ids: list[UUID]
    resource_name: str = ""
    parent_id: UUID | None = None
    owner: HousekeepingOwner | None = None
    identity: HousekeepingIdentity = Field(default_factory=HousekeepingIdentity)


class HousekeepingPlannedActionList(BaseModel):
    items: list[HousekeepingPlannedActionRead]


class HousekeepingDependant(BaseModel):
    resource_type: str
    resource_id: UUID
    name: str


class McpServerUsage(BaseModel):
    """What an organization MCP server's Usage card adds: what archiving it stops, and
    what holds it without calling a tool."""

    checks_per_day: int = Field(description="The most health checks a day archiving stops.")
    outage_alerts_30d: int
    routines: int
    watches: int
    workflows: int


class EvalSuiteUsage(BaseModel):
    """What an eval suite's Usage card adds: how much of its running checked something new."""

    runs_30d: int
    scheduled_30d: int
    after_change_30d: int
    """Scheduled runs that followed a change to the agent or what it reads."""


class WorkflowUsage(BaseModel):
    """What a workflow's Usage card adds: how often it ran, and what started it last."""

    runs_30d: int
    """Runs it started in the last 30 days; an editor's test run is not counted."""
    last_trigger: str | None
    """What started its newest run on record, such as `schedule` or `webhook`."""


class ResourceUsageRead(BaseModel):
    """What the Usage card of one resource shows."""

    resource_type: str
    resource_id: UUID
    last_used_at: datetime | None
    last_used_by_user_id: UUID | None
    unused_since: datetime | None
    """When idleness is counted from: the last use, or when tracking started."""
    as_of: datetime | None
    keep: HousekeepingKeepRead | None
    planned_action: HousekeepingPlanned | None = None
    """What housekeeping will do to the resource by itself, and when, unless somebody acts."""
    muted: bool = False
    """The caller chose never to be reminded about the resource; nobody else's view changes."""
    cost_30d_usd: Decimal | None
    """Spent in the last 30 days, an agent's evals left out; null when the caller may not
    see spending."""
    eval_cost_30d_usd: Decimal | None = None
    """What evaluating an agent cost in the last 30 days; null for other resources."""
    never_used: bool = False
    """No use was ever recorded, and recording began before the resource existed."""
    fires_30d: int | None = None
    """Runs a routine or watch started in the last 30 days; null for other resources."""
    read_days_60d: int | None = None
    """Days its output was read, or a knowledge base searched, in the last 60; null for others."""
    syncs_30d: int | None = None
    """Syncs a knowledge base started in the last 30 days; null for other resources."""
    mcp: McpServerUsage | None = None
    """Set for an MCP connection only."""
    chats_30d: int | None = None
    """Chats a channel bot had a message in during the last 30 days; null for others."""
    eval_suite: EvalSuiteUsage | None = None
    """Set for an eval suite only."""
    workflow: WorkflowUsage | None = None
    """Set for a workflow only."""
    dependants: list[HousekeepingDependant]
    hidden_dependants: int = 0
    """Dependants the caller may not see, counted but not named."""


class HousekeepingDigestItem(BaseModel):
    """One resource a member could clean up, as the weekly digest lists it.

    `path` opens its detail panel on the Housekeeping page, where the digest links it.
    """

    resource_type: str
    resource_id: UUID
    name: str
    reason: str
    estimated_monthly_usd: Decimal | None
    path: str


class HousekeepingDigestType(BaseModel):
    """How many resources of one type wait for review, and the tab that lists them.

    `label` is the type and its count in the reader's language, as the console's
    Housekeeping card words it.
    """

    resource_type: str
    label: str
    count: int
    path: str


class HousekeepingDigestOrganization(BaseModel):
    """The organization-wide part of the digest, for its owners and admins."""

    count: int
    estimated_monthly_usd: Decimal | None
    estimated_monthly_reported: Decimal | None = None
    """The saving in the reporting currency, each part converted and rounded before adding."""
    types: list[HousekeepingDigestType]
    keeps_expiring: int


class HousekeepingDigest(BaseModel):
    """What one member is told on Monday morning about what they could clean up.

    The counts are the reader's own Housekeeping card at `as_of`, in their time
    zone; `path` is where that card, or the list holding their suggestions, is.
    """

    locale: str
    organization_name: str
    as_of: datetime
    path: str
    count: int
    estimated_monthly_usd: Decimal | None
    estimated_monthly_reported: Decimal | None = None
    """The saving in the reporting currency, each part converted and rounded before adding."""
    items: list[HousekeepingDigestItem]
    types: list[HousekeepingDigestType]
    organization: HousekeepingDigestOrganization | None


ActivityMeasure = Literal[
    "runs",
    "fires",
    "opened_days",
    "read_days",
    "syncs",
    "search_days",
    "uses",
    "messages",
    "calls",
    "eval_runs",
]
"""What one series of a resource's activity counts."""

ActivityGap = Literal["created", "retention", "tracking_started"]
"""Why a resource's activity starts later than the window does."""


class ActivityWeek(BaseModel):
    """One Monday-started week of a resource's activity.

    A week before `series_start` is not kept: its counts are null, never zero,
    because nothing on record says what happened in it.
    """

    week_start: date
    kept: bool
    primary: int | None
    secondary: int | None = None
    flagged: int | None = None
    """An agent's runs on the model its suggestion is about."""
    cost_usd: Decimal | None = None
    """What the week's runs spent; null without money, or where the count's rows carry no cost."""


class ActivityMarker(BaseModel):
    """A dated event drawn across the chart; it may fall before the window."""

    kind: Literal["last_used", "model_change"]
    at: datetime
    model_label: str | None = None
    """For a model change: the label of the model the agent moved to."""


class ActivityFigures(BaseModel):
    """Totals over the kept weeks that the series alone do not show; null where not offered."""

    failed: int | None = None
    """A workflow's runs still on record that failed."""
    callers: int | None = None
    """The agents that called an MCP connection here."""
    people: int | None = None
    """The people who wrote to a channel bot."""
    agents: int | None = None
    """The agents that used a skill, those the reader may not see among them."""


class HousekeepingActivity(BaseModel):
    """A resource's activity over the last 13 weeks, for its detail panel."""

    primary: ActivityMeasure
    secondary: ActivityMeasure | None
    weeks: list[ActivityWeek]
    series_start: date
    """The first week whose data is complete."""
    gap_reason: ActivityGap | None
    """Why `series_start` is later than the window's first week; null when it is not."""
    markers: list[ActivityMarker]
    figures: ActivityFigures


class MonthCost(BaseModel):
    """What a resource spent in one calendar month, in the reader's time zone."""

    month: date
    cost_usd: Decimal | None
    """Null when retention removed part of the month, whose total is then unknown."""
    kept: bool
    partial: bool
    """The current month, so far."""


TimelineKind = Literal[
    "created",
    "first_published",
    "last_used",
    "last_changed",
    "suggestion_raised",
    "action_planned",
    "kept_until",
    "expires",
]


class HousekeepingTimelineEvent(BaseModel):
    """One dated fact about a resource, for a panel without per-day activity."""

    kind: TimelineKind
    at: datetime
    actor_user_id: UUID | None = None


class HousekeepingItemRead(BaseModel):
    """Everything the Housekeeping detail panel shows about one resource.

    Every amount is null for a caller who may not see spending: `monthly_cost_usd`,
    `monthly_costs`, each week's `cost_usd`, and each suggestion's saving.
    """

    resource_type: str
    resource_id: UUID
    name: str
    identity: HousekeepingIdentity
    owner: HousekeepingOwner | None
    parent_id: UUID | None
    created_at: datetime | None
    muted: bool
    suggestions: list[HousekeepingFindingRead]
    planned_action: HousekeepingPlannedActionRead | None
    keep: HousekeepingKeepRead | None
    activity: HousekeepingActivity | None
    """Null for a resource without per-day records: an API key, a secret, a skill fork."""
    monthly_cost_usd: Decimal | None
    """Spend over the last 30 days; null without money or without a cost of its own."""
    monthly_costs: list[MonthCost] | None
    timeline: list[HousekeepingTimelineEvent]
    history: list[HousekeepingHistoryItem]
    history_total: int
    usage: ResourceUsageRead | None
    """The resource's Usage card, for the types that have one."""


class HousekeepingEstateItem(BaseModel):
    """One item an inactive member owns, as their review lists it."""

    resource_type: EstateResourceType
    resource_id: UUID
    name: str
    others_use: bool
    """Somebody else used it inside the rule's window, or another owner's live agent binds it."""
    actions: list[EstateAction]
    agent_id: UUID | None = None
    """A routine's agent, which addresses it; null for every other kind."""


RemovalStepKind = Literal[
    "groups",
    "shares",
    "rooms",
    "connected_apps",
    "api_keys",
    "coding_workspaces",
    "coding_accounts",
    "account_connections",
    "routines",
    "phone_contact",
    "subscription_sign_ins",
    "page_edit_consents",
]


class HousekeepingRemovalStep(BaseModel):
    """One thing removing the member ends, in the order removal does it.

    Attributes:
        what: Which step: group memberships, items shared with them directly, rooms and
            direct conversations, connected apps, API keys, personal coding workspaces and
            accounts, account connections, routines they created (stopped, back to waiting
            for review), their phone contact, their subscription sign-ins, and the standing
            consent to editors republishing their pages.
        count: How many it touches now; `None` where nothing here can count it.
    """

    what: RemovalStepKind
    count: int | None


class HousekeepingMemberRemoval(BaseModel):
    """Removal offered on a member's review, with what it ends and what it leaves.

    Attributes:
        days_inactive: Days since the member last acted here, or joined.
        threshold_days: The organization's removal threshold.
        revokes: Every step removal takes, counted where it can be.
        owned: Items the member owns here, personal ones included. They stay theirs;
            nothing is reassigned.
    """

    days_inactive: int
    threshold_days: int
    revokes: list[HousekeepingRemovalStep]
    owned: int


class HousekeepingMemberEstate(BaseModel):
    """What an inactive member owns in the organization, for the people who review them."""

    membership_id: UUID
    user_id: UUID
    name: str
    since: datetime
    """The start of the window "others use it" is judged in."""
    inactive_user_ids: list[UUID]
    """Members who stopped acting here too, by the same threshold: none can receive an item."""
    items: list[HousekeepingEstateItem]
    personal: int
    """Watches and personal knowledge bases: only the member can stop them."""
    removal: HousekeepingMemberRemoval | None = None
    """Present only when the caller may remove the member from here now."""


class HousekeepingWindDownItem(BaseModel):
    """One action to take on one of the member's items."""

    resource_type: EstateResourceType
    resource_id: UUID
    action: WindDownAction
    to_user_id: UUID | None = None
    """The new owner, for `transfer` and only for it."""

    @model_validator(mode="after")
    def _recipient_only_for_transfer(self) -> Self:
        if (self.action == "transfer") != (self.to_user_id is not None):
            raise ValueError("to_user_id names the new owner of a transfer, and only of one")
        return self


class HousekeepingWindDown(BaseModel):
    """The items to wind down for an inactive member, or to bring back to undo it."""

    items: list[HousekeepingWindDownItem] = Field(min_length=1, max_length=200)


class HousekeepingWindDownOutcome(BaseModel):
    """What happened to one item: done, or refused with the reason the owning service gave."""

    resource_type: EstateResourceType
    resource_id: UUID
    action: WindDownAction
    done: bool
    message: str | None
    """Why the item was refused; null when it was done."""


class HousekeepingWindDownResult(BaseModel):
    """Every item's outcome, in the order they were sent."""

    outcomes: list[HousekeepingWindDownOutcome]
