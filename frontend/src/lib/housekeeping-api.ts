/**
 * API client for housekeeping: the organization's thresholds and the suggestions
 * they raise.
 *
 * Each suggestion type is raised once a resource has gone unused for its number
 * of days, and an organization may switch a type off. The server resolves every
 * type against its default, so a read always holds all of them. The pattern
 * types have fixed parameters and are only switched on or off.
 */

import type { BoundResource } from "./agent-unbind";
import { apiClient } from "./api-client";
import type { ScheduleKind } from "@/types/triggers";

/**
 * Every type with a number of days, in the order the settings card shows them:
 * the suggestion types, and the policy that revokes API keys nobody uses.
 */
export const HOUSEKEEPING_RULES = [
  "agent",
  "workflow",
  "routine_unread",
  "routine_paused",
  "knowledge_base",
  "skill",
  "mcp_connection",
  "channel_bot",
  "model_profile",
  "member_inactive",
  "member_removal",
  "api_access_unused",
  "api_access_never_used",
  "vault_key",
  "key_auto_revoke_policy",
  "delete_after_archived",
] as const;

export type HousekeepingRuleKey = (typeof HOUSEKEEPING_RULES)[number];

/** The pattern types, which an organization only switches on or off. */
export const HOUSEKEEPING_SWITCHES = [
  "routine_cadence",
  "routine_unchanged",
  "kb_sync_cadence",
  "kb_noop_sync",
  "eval_schedule_unchanged",
  "agent_expensive_model",
  "auto_pause",
] as const;

export type HousekeepingSwitchKey = (typeof HOUSEKEEPING_SWITCHES)[number];

/** The pattern types the settings card lists under each threshold type. */
export const SWITCHES_AFTER: Partial<Record<HousekeepingRuleKey, HousekeepingSwitchKey[]>> = {
  agent: ["agent_expensive_model"],
  routine_paused: ["routine_cadence", "routine_unchanged"],
  knowledge_base: ["kb_sync_cadence", "kb_noop_sync"],
  channel_bot: ["eval_schedule_unchanged"],
};

export interface HousekeepingRule {
  enabled: boolean;
  days: number;
}

export interface HousekeepingSwitch {
  enabled: boolean;
}

export type HousekeepingSettings = Record<HousekeepingRuleKey, HousekeepingRule> &
  Record<HousekeepingSwitchKey, HousekeepingSwitch> & {
    /** Housekeeping as a whole; off, nothing is judged, suggested, paused or revoked. */
    enabled: boolean;
  };

/** The types to change; a type or a field left out keeps its current value. */
export type HousekeepingSettingsUpdate = Partial<
  Record<HousekeepingRuleKey, Partial<HousekeepingRule>> &
    Record<HousekeepingSwitchKey, Partial<HousekeepingSwitch>> & { enabled: boolean }
>;

/** The smallest and largest threshold a type accepts, as the server checks it. */
export function dayBounds(key: HousekeepingRuleKey): { min: number; max: number } {
  if (key === "delete_after_archived") return { min: 90, max: 1095 };
  if (key === "key_auto_revoke_policy") return { min: 30, max: 365 };
  if (key === "member_inactive") return { min: 14, max: 365 };
  if (key === "member_removal") return { min: 30, max: 730 };
  return { min: 7, max: 730 };
}

const PATH = "/housekeeping/settings";

export async function getHousekeepingSettings(): Promise<HousekeepingSettings> {
  return apiClient.get<HousekeepingSettings>(PATH);
}

export async function updateHousekeepingSettings(
  update: HousekeepingSettingsUpdate,
): Promise<HousekeepingSettings> {
  return apiClient.patch<HousekeepingSettings>(PATH, update);
}

export type HousekeepingResourceType =
  | "agent"
  | "workflow"
  | "routine"
  | "watch"
  | "knowledge_base"
  | "skill"
  | "skill_fork"
  | "mcp_connection"
  | "channel_bot"
  | "api_key"
  | "secret"
  | "eval_suite"
  | "model_profile"
  | "member";
export type KeepReason = "seasonal" | "used_outside_platform" | "other";
export type KeepDuration = "3m" | "6m" | "never";
export type SnoozeDuration = "1w" | "1m";

/** Whom a resource belongs to; the read sends null for one the organization owns. */
export interface HousekeepingOwner {
  user_id: string;
  /** Null when the person has no full name on record. */
  name: string | null;
}

/** What draws a resource as itself on the Housekeeping page; each type fills its own fields. */
export interface HousekeepingIdentity {
  /** An agent's handle, picture and colour, for `AgentAvatar`. */
  slug?: string | null;
  has_avatar?: boolean | null;
  avatar_color?: number | null;
  /** A routine's schedule, and whether it or a watch is switched on. */
  schedule_kind?: ScheduleKind | null;
  interval_seconds?: number | null;
  cron_expression?: string | null;
  time_zone?: string | null;
  active?: boolean | null;
  /** How often a watch checks. */
  cadence_minutes?: number | null;
  /** A channel bot's chat platform. */
  platform?: string | null;
  /** A model's provider. */
  provider?: string | null;
  /** An MCP server's address, its catalog entry and the mark the catalog names. */
  server_url?: string | null;
  catalog_key?: string | null;
  icon?: string | null;
  /** The connectors a knowledge base syncs from, none for uploads alone. */
  source_types?: string[] | null;
  /** The start of an API key, as its list shows it. */
  prefix?: string | null;
}

/** One open suggestion about one resource. */
export interface HousekeepingFinding {
  id: string;
  resource_type: HousekeepingResourceType;
  resource_id: string;
  /** The resource's name, or empty for a routine nobody named. */
  resource_name: string;
  /** The agent a routine or an eval suite belongs to, or a fork's skill: their routes need it. */
  parent_id?: string | null;
  rule: string;
  reason_key: string;
  /** What the reason's copy interpolates; money values only when the caller may see spending. */
  params: Record<string, HousekeepingParam>;
  estimated_monthly_usd: string | null;
  personal: boolean;
  evidence_as_of: string;
  first_seen_at: string;
  snoozed_until: string | null;
  /** What housekeeping will do to the resource by itself, and when, unless somebody acts. */
  planned_action?: HousekeepingPlanned | null;
  owner?: HousekeepingOwner | null;
  identity?: HousekeepingIdentity | null;
}

/** A pause or revocation housekeeping announced on a resource and has not carried out yet. */
export interface HousekeepingPlanned {
  kind: "pause" | "revoke";
  warned_at: string;
  due_at: string;
}

interface HousekeepingFindingList {
  items: HousekeepingFinding[];
  total: number;
  as_of: string | null;
  /** False while the organization has housekeeping switched off; nothing is listed then. */
  enabled: boolean;
}

export interface HousekeepingSummaryItem {
  resource_type: HousekeepingResourceType;
  count: number;
  oldest_since: string;
  newest_since: string;
  estimated_monthly_usd: string | null;
  /**
   * The same saving in the reporting currency, each resource's part converted and
   * rounded to the cent before they are added; what the console shows for the type.
   */
  estimated_monthly_reported: string | null;
}

export interface HousekeepingSummary {
  items: HousekeepingSummaryItem[];
  as_of: string | null;
  money_visible: boolean;
  /** False while the organization has housekeeping switched off; nothing is counted then. */
  enabled: boolean;
}

export interface HousekeepingWeek {
  /** The Monday the week starts on, in the caller's own time zone. */
  week_start: string;
  count: number;
  estimated_monthly_usd: string | null;
  /** The same saving in the reporting currency, added up as a summary item's is. */
  estimated_monthly_reported: string | null;
}

/** What the caller had to review at the end of each of the last eight weeks, oldest first. */
export interface HousekeepingWeeklySeries {
  weeks: HousekeepingWeek[];
  money_visible: boolean;
}

export interface HousekeepingKeep {
  id: string;
  resource_type: HousekeepingResourceType;
  resource_id: string;
  reason: KeepReason;
  note: string | null;
  expires_at: string | null;
  created_at: string;
  decided_by_user_id: string | null;
  /** Set where a keep is read back; null when its author was erased or elsewhere. */
  decided_by_name: string | null;
  /** The kept resource's name and parent, set on the keeps list. */
  resource_name?: string;
  parent_id?: string | null;
  owner?: HousekeepingOwner | null;
  identity?: HousekeepingIdentity | null;
  /** When the pause this keep called off comes back if it is withdrawn; null when none would. */
  pause_returns_on?: string | null;
}

/** The query naming one resource type, or none for every type. */
function ofType(resourceType?: HousekeepingResourceType): Record<string, string> {
  return resourceType === undefined ? {} : { resource_type: resourceType };
}

/** The keeps in effect on the resources the caller may act on, of one type or of all. */
export async function listKeeps(
  resourceType?: HousekeepingResourceType,
): Promise<HousekeepingKeep[]> {
  const page = await apiClient.get<{ items: HousekeepingKeep[] }>("/housekeeping/keeps", {
    params: ofType(resourceType),
  });
  return page.items;
}

export interface HousekeepingKeepCreate {
  resource_type: HousekeepingResourceType;
  resource_id: string;
  reason: KeepReason;
  note?: string | null;
  duration: KeepDuration;
}

/** What the Usage card of one resource shows. */
export interface ResourceUsage {
  resource_type: HousekeepingResourceType;
  resource_id: string;
  last_used_at: string | null;
  last_used_by_user_id: string | null;
  unused_since: string | null;
  as_of: string | null;
  keep: HousekeepingKeep | null;
  /** What housekeeping will do to the resource by itself, and when, unless somebody acts. */
  planned_action?: HousekeepingPlanned | null;
  /** The caller chose never to be reminded about it; nobody else's view changes. */
  muted?: boolean;
  /** Spent in 30 days, an agent's evals left out. */
  cost_30d_usd: string | null;
  /** What evaluating an agent cost in 30 days; null for other resources. */
  eval_cost_30d_usd?: string | null;
  /** No use was ever recorded, and recording began before the resource existed. */
  never_used?: boolean;
  fires_30d: number | null;
  read_days_60d: number | null;
  /** Syncs a knowledge base started in 30 days; null for other resources. */
  syncs_30d: number | null;
  /** What archiving an organization MCP server stops, and what holds it; null for others. */
  mcp?: {
    checks_per_day: number;
    outage_alerts_30d: number;
    routines: number;
    watches: number;
    workflows: number;
  } | null;
  /** Chats a channel bot had a message in during 30 days; null for other resources. */
  chats_30d?: number | null;
  /** How much of an eval suite's running checked something new; null for other resources. */
  eval_suite?: {
    runs_30d: number;
    scheduled_30d: number;
    /** Scheduled runs that followed a change to the agent or what it reads. */
    after_change_30d: number;
  } | null;
  /** How often a workflow ran, test runs left out, and what started it last; null for others. */
  workflow?: {
    runs_30d: number;
    last_trigger: string | null;
  } | null;
  dependants: { resource_type: string; resource_id: string; name: string }[];
  /** Dependants the caller may not see, counted but not named. */
  hidden_dependants: number;
}

const PAGE = 100;

/** Every open suggestion of one resource type, or of all of them, all pages read. */
export async function listHousekeepingFindings(
  resourceType?: HousekeepingResourceType,
): Promise<HousekeepingFinding[]> {
  const items: HousekeepingFinding[] = [];
  for (let skip = 0; ; skip += PAGE) {
    const page = await apiClient.get<HousekeepingFindingList>("/housekeeping/findings", {
      params: { ...ofType(resourceType), skip: String(skip), limit: String(PAGE) },
    });
    items.push(...page.items);
    if (page.items.length < PAGE || items.length >= page.total) return items;
  }
}

/** A pause the housekeeping policy announced, or made and still in effect. */
export interface PlannedPause {
  id: string;
  /** A pause, or an API key's revocation; a revocation is listed only while pending. */
  kind?: "pause" | "revoke";
  resource_type: "routine" | "knowledge_base" | "api_key";
  resource_id: string;
  warned_at: string;
  due_at: string;
  /** When it paused the resource; null while it is only announced. */
  done_at: string | null;
  /** The scheduled sources a knowledge base's pause switched off. */
  source_ids: string[];
  /** The resource's name, or empty for a routine nobody named. */
  resource_name?: string;
  /** The agent a routine belongs to: its route needs it. */
  parent_id?: string | null;
  owner?: HousekeepingOwner | null;
  identity?: HousekeepingIdentity | null;
}

/** Every pause and revocation announced on what the caller may act on, whatever its type. */
export async function listPlannedActions(): Promise<PlannedPause[]> {
  const page = await apiClient.get<{ items: PlannedPause[] }>("/housekeeping/planned-actions");
  return page.items;
}

export async function listPlannedPauses(
  resourceType: PlannedPause["resource_type"],
): Promise<PlannedPause[]> {
  const page = await apiClient.get<{ items: PlannedPause[] }>("/housekeeping/planned-actions", {
    params: { resource_type: resourceType },
  });
  return page.items;
}

export type HousekeepingHistoryKind =
  | "resolved"
  | "settings_updated"
  | "kept"
  | "keep_withdrawn"
  | "keep_expired"
  | "paused_by_policy"
  | "revoked_by_policy"
  | "pause_called_off"
  | "archived"
  | "deleted"
  | "paused"
  | "deactivated"
  | "revoked"
  | "changed"
  | "restored"
  | "resumed"
  | "pause_planned"
  | "pause_replanned"
  | "revocation_planned"
  | "revocation_withdrawn"
  | "pause_failed"
  | "revoke_failed"
  | "muted"
  | "unmuted"
  | "snoozed"
  | "unsnoozed"
  | "wound_down"
  | "member_removed";

/** An API key (its prefix), an in-app assistant, an AI client, a routine (its name), or an
 * environment's automatic promotion. */
export interface HousekeepingVia {
  kind:
    | "api_key"
    | "assistant"
    | "ai_client"
    | "routine"
    | "promotion"
    | "member_removed"
    | "member_left";
  label: string | null;
}

/** One setting a settings change moved: `enabled` is housekeeping as a whole. */
export interface HousekeepingSettingChange {
  setting: string;
  value: "enabled" | "days";
  before: boolean | number;
  after: boolean | number;
}

/** One thing decided or done about housekeeping, as the organization's history lists it. */
export interface HousekeepingHistoryItem {
  id: string;
  at: string;
  kind: HousekeepingHistoryKind;
  /** Null when the policy did it on its own. */
  actor_user_id: string | null;
  /** Null when the person was erased, or has no name on record. */
  actor_name: string | null;
  /** What the person acted through, when it was not themselves at the console. */
  via: HousekeepingVia | null;
  /** Nobody acted and housekeeping did not write it either. */
  system: boolean;
  resource_type: HousekeepingResourceType | null;
  resource_id: string | null;
  resource_name: string | null;
  /** A keep's reason, why a pause was called off, or the suggestion's reason; `pause_planned` or `paused_by_housekeeping` when a pause, not a suggestion, was open. */
  reason: string | null;
  days: number | null;
  /** The suggestion's own figures, which its reason is worded with. */
  params: Record<string, HousekeepingParam>;
  fields: string[];
  /** For an archived agent, how many of each kind the archive switched off with it. */
  stopped: Record<string, number>;
  /** For a planned pause or revocation, when it was to happen. */
  due_at: string | null;
  /** For a keep, or one that ran out, when it was set to end. */
  until: string | null;
  /** For a settings change, each value it moved; empty on an entry from before they were kept. */
  settings: HousekeepingSettingChange[];
  /** For a change that settled a suggestion: which part changed, e.g. `model`. */
  change: string | null;
  /** What that part was and is now, where the change has a value. */
  before: HousekeepingParam;
  after: HousekeepingParam;
  /** For a change that settled a suggestion, when a later pass raised the same one again. */
  suggested_again_at: string | null;
}

export interface HousekeepingHistoryPage {
  items: HousekeepingHistoryItem[];
  total: number;
}

/**
 * Narrows the history to what one person did, to one type of resource, or to one resource
 * of that type; null for any. `resource` is read only with `type`.
 */
export interface HousekeepingHistoryFilters {
  actor: string | null;
  type: HousekeepingResourceType | null;
  resource: string | null;
}

export const ANY_HISTORY: HousekeepingHistoryFilters = { actor: null, type: null, resource: null };

export async function listHousekeepingHistory(
  skip: number,
  limit: number,
  own: boolean,
  filters: HousekeepingHistoryFilters,
): Promise<HousekeepingHistoryPage> {
  return apiClient.get<HousekeepingHistoryPage>("/housekeeping/history", {
    params: {
      skip: String(skip),
      limit: String(limit),
      own: String(own),
      ...(filters.actor === null ? {} : { actor_user_id: filters.actor }),
      ...(filters.type === null ? {} : { resource_type: filters.type }),
      ...(filters.type === null || filters.resource === null
        ? {}
        : { resource_id: filters.resource }),
    },
  });
}

/** What one series of a resource's activity counts. */
export type ActivityMeasure =
  | "runs"
  | "fires"
  | "opened_days"
  | "read_days"
  | "syncs"
  | "search_days"
  | "uses"
  | "messages"
  | "calls"
  | "eval_runs";

/** Why a resource's activity starts later than the window does. */
export type ActivityGap = "created" | "retention" | "tracking_started";

/** One Monday-started week; a week not kept has null counts, never zero. */
export interface ActivityWeek {
  week_start: string;
  kept: boolean;
  primary: number | null;
  secondary: number | null;
  /** An agent's runs on the model its cost suggestion is about. */
  flagged: number | null;
  cost_usd: string | null;
}

/** A dated event drawn across the chart; it may fall before the window. */
export interface ActivityMarker {
  kind: "last_used" | "model_change";
  at: string;
  /** For a model change, the label of the model the agent moved to. */
  model_label: string | null;
}

/** A resource's activity over the last 13 weeks, oldest first. */
export interface HousekeepingActivity {
  primary: ActivityMeasure;
  secondary: ActivityMeasure | null;
  weeks: ActivityWeek[];
  /** The first week whose data is complete. */
  series_start: string;
  gap_reason: ActivityGap | null;
  markers: ActivityMarker[];
  figures: {
    failed: number | null;
    callers: number | null;
    people: number | null;
    /** For a skill, how many agents used it, those the reader may not see among them. */
    agents: number | null;
  };
}

/** What a resource spent in one calendar month; null where retention cut into it. */
export interface MonthCost {
  month: string;
  cost_usd: string | null;
  kept: boolean;
  /** The current month, so far. */
  partial: boolean;
}

export type TimelineKind =
  | "created"
  | "first_published"
  | "last_used"
  | "last_changed"
  | "suggestion_raised"
  | "action_planned"
  | "kept_until"
  | "expires";

export interface HousekeepingTimelineEvent {
  kind: TimelineKind;
  at: string;
  actor_user_id: string | null;
}

/**
 * Everything the Housekeeping detail panel shows about one resource. Every amount is
 * null for a caller who may not see spending.
 */
export interface HousekeepingItem {
  resource_type: HousekeepingResourceType;
  resource_id: string;
  name: string;
  identity: HousekeepingIdentity;
  owner: HousekeepingOwner | null;
  parent_id: string | null;
  created_at: string | null;
  muted: boolean;
  suggestions: HousekeepingFinding[];
  planned_action: PlannedPause | null;
  keep: HousekeepingKeep | null;
  /** Null for a resource without per-day records: an API key, a secret, a skill fork. */
  activity: HousekeepingActivity | null;
  monthly_cost_usd: string | null;
  monthly_costs: MonthCost[] | null;
  timeline: HousekeepingTimelineEvent[];
  history: HousekeepingHistoryItem[];
  history_total: number;
  usage: ResourceUsage | null;
}

export async function getHousekeepingItem(
  resourceType: HousekeepingResourceType,
  resourceId: string,
): Promise<HousekeepingItem> {
  return apiClient.get<HousekeepingItem>(`/housekeeping/items/${resourceType}/${resourceId}`);
}

export async function getHousekeepingSummary(): Promise<HousekeepingSummary> {
  return apiClient.get<HousekeepingSummary>("/housekeeping/summary");
}

export async function getHousekeepingWeekly(): Promise<HousekeepingWeeklySeries> {
  return apiClient.get<HousekeepingWeeklySeries>("/housekeeping/summary/weekly");
}

export async function keepResource(keep: HousekeepingKeepCreate): Promise<HousekeepingKeep> {
  return apiClient.post<HousekeepingKeep>("/housekeeping/keeps", keep);
}

export async function revokeKeep(keepId: string): Promise<void> {
  await apiClient.delete(`/housekeeping/keeps/${keepId}`);
}

export async function snoozeFinding(findingId: string, duration: SnoozeDuration): Promise<void> {
  await apiClient.post(`/housekeeping/findings/${findingId}/snooze`, { duration });
}

/** Show a snoozed suggestion to the caller again at once. */
export async function unsnoozeFinding(findingId: string): Promise<void> {
  await apiClient.delete(`/housekeeping/findings/${findingId}/snooze`);
}

/** Never remind the caller about a resource again, whatever flags it. */
export async function muteResource(
  resourceType: HousekeepingResourceType,
  resourceId: string,
): Promise<void> {
  await apiClient.put(`/housekeeping/resources/${resourceType}/${resourceId}/mute`);
}

/** A resource the caller chose never to be reminded about. */
export interface HousekeepingMute {
  resource_type: HousekeepingResourceType;
  resource_id: string;
  resource_name: string;
  muted_at: string;
  parent_id?: string | null;
  owner?: HousekeepingOwner | null;
  identity?: HousekeepingIdentity | null;
}

/** The caller's own Never choices on one type of resource or on all, the latest first. */
export async function listMutes(
  resourceType?: HousekeepingResourceType,
): Promise<HousekeepingMute[]> {
  const page = await apiClient.get<{ items: HousekeepingMute[] }>("/housekeeping/mutes", {
    params: ofType(resourceType),
  });
  return page.items;
}

export async function unmuteResource(
  resourceType: HousekeepingResourceType,
  resourceId: string,
): Promise<void> {
  await apiClient.delete(`/housekeeping/resources/${resourceType}/${resourceId}/mute`);
}

export async function getResourceUsage(
  resourceType: HousekeepingResourceType,
  resourceId: string,
): Promise<ResourceUsage> {
  return apiClient.get<ResourceUsage>(
    `/housekeeping/resources/${resourceType}/${resourceId}/usage`,
  );
}

/** One value of a suggestion's `params`: JSON, as the server stored it. */
export type HousekeepingParam =
  string | number | boolean | null | HousekeepingParam[] | { [key: string]: HousekeepingParam };

/** The archived resources an agent's suggestion names, in the order it names them. */
export function archivedBindingsOf(
  finding: HousekeepingFinding,
): (BoundResource & { name: string })[] {
  const bindings = finding.params.bindings;
  if (!Array.isArray(bindings)) return [];
  return bindings.flatMap((binding) => {
    if (typeof binding !== "object" || binding === null || Array.isArray(binding)) return [];
    const { type, id, name } = binding;
    return (type === "skill" || type === "knowledge_base" || type === "mcp_connection") &&
      typeof id === "string" &&
      typeof name === "string"
      ? [{ type, id, name }]
      : [];
  });
}

/**
 * Whether a suggestion still fits the resource as it stands now. A suggestion
 * closes on the next nightly pass; until then, one the person already acted on -
 * paused, archived, published or restored since - is not shown as waiting. A
 * channel bot has no archive: switched off is the state its delete suggestion is
 * about.
 */
export function stillApplies(
  finding: HousekeepingFinding,
  state: { active: boolean; archived: boolean; published?: boolean },
): boolean {
  if (finding.reason_key === "archived_long" || finding.reason_key === "deactivated_long") {
    return state.archived;
  }
  if (state.archived) return false;
  if (finding.reason_key === "never_published" && state.published) return false;
  return finding.reason_key === "paused_long" ? !state.active : state.active;
}

/** What a member's review lists: the kinds an administrator may wind down for them. */
export type EstateResourceType =
  "agent" | "routine" | "workflow" | "knowledge_base" | "skill" | "mcp_connection" | "api_key";

export type EstateAction = "archive" | "pause" | "revoke" | "transfer";

/** What a review may do to one item: an estate action, or the inverse that undoes it. */
export type WindDownAction = "archive" | "unarchive" | "pause" | "resume" | "revoke" | "transfer";

/** One item an inactive member owns. */
export interface EstateItem {
  resource_type: EstateResourceType;
  resource_id: string;
  name: string;
  /** Somebody else used it inside the rule's window, or another owner's agent binds it. */
  others_use: boolean;
  /** What winding it down does first, then any alternative: a running routine pauses. */
  actions: [EstateAction, ...EstateAction[]];
  /** A routine's agent, which addresses it; null for every other kind. */
  agent_id?: string | null;
}

/** What an inactive member owns in the organization, for the people who review them. */
export interface MemberEstate {
  membership_id: string;
  user_id: string;
  name: string;
  since: string;
  /** Members who stopped acting here too: none of them can receive an item. */
  inactive_user_ids: string[];
  items: EstateItem[];
  /** Watches and personal knowledge bases, which only the member can stop. */
  personal: number;
  /** Present only when the caller may remove the member from here now. */
  removal: MemberRemoval | null;
}

/** One thing removing a member ends, in the order removal does it. */
export type RemovalStepKind =
  | "groups"
  | "shares"
  | "rooms"
  | "connected_apps"
  | "api_keys"
  | "coding_workspaces"
  | "coding_accounts"
  | "account_connections"
  | "routines"
  | "phone_contact"
  | "subscription_sign_ins"
  | "page_edit_consents";

export interface RemovalStep {
  what: RemovalStepKind;
  /** How many it touches now; null where it cannot be counted. */
  count: number | null;
}

/** Removal offered on a member's review: what it ends, and what stays theirs. */
export interface MemberRemoval {
  days_inactive: number;
  threshold_days: number;
  revokes: RemovalStep[];
  /** Items they own here; they stay theirs and nothing is reassigned. */
  owned: number;
}

export interface WindDownItem {
  resource_type: EstateResourceType;
  resource_id: string;
  action: WindDownAction;
  /** The new owner, for `transfer` only. */
  to_user_id?: string;
}

/** What became of one item: done, or refused with the reason. */
export type WindDownOutcome = WindDownItem &
  ({ done: true; message: null } | { done: false; message: string });

/**
 * The inverse that brings an item back; none for a revoked key, and none here for a
 * transfer, which is handed back through the item's own owner route.
 */
export const UNDO_ACTION: Record<WindDownAction, WindDownAction | null> = {
  archive: "unarchive",
  pause: "resume",
  revoke: null,
  transfer: null,
  unarchive: "archive",
  resume: "pause",
};

export async function getMemberEstate(membershipId: string): Promise<MemberEstate> {
  return apiClient.get<MemberEstate>(`/housekeeping/members/${membershipId}/estate`);
}

export async function windDownMember(
  membershipId: string,
  items: WindDownItem[],
): Promise<WindDownOutcome[]> {
  const result = await apiClient.post<{ outcomes: WindDownOutcome[] }>(
    `/housekeeping/members/${membershipId}/wind-down`,
    { items },
  );
  return result.outcomes;
}

/** Remove a reviewed inactive member from the organization; it cannot be undone. */
export async function removeMember(membershipId: string): Promise<void> {
  await apiClient.post<void>(`/housekeeping/members/${membershipId}/remove`);
}
