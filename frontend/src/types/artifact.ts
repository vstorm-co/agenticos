/** The independent display preference for an app frame. */
export type ArtifactTheme = "light" | "dark";

/**
 * Types for published artifacts, mirroring `app/schemas/artifact.py`.
 *
 * An artifact is a page an agent published - a report, a small dashboard - that
 * people open under a link. Its content changes only when the agent republishes
 * it, so nothing here carries a body: the page is loaded into a sandboxed frame
 * from a short-lived signed address (`ArtifactView`).
 */

import type { PresentedFile } from "@/lib/presented-file";
import type { SlidePage } from "./artifact-slides";
import type { ParkedQuestion } from "./runs";
import type { Visibility } from "./sharing";
import type { ColumnTypeName } from "./tables";

export type ArtifactMediaType = "text/html" | "text/markdown";

/**
 * Where a version's data stands with the page's owner. `not_needed`: it reads none.
 * `withdrawn`: it was consented, but an editor withdrew it or the owner it was given
 * under is no longer the page's.
 */
export type ConsentState = "not_needed" | "pending" | "consented" | "declined" | "withdrawn";

export interface ArtifactVersion {
  id: string;
  number: number;
  media_type: ArtifactMediaType;
  size_bytes: number;
  /** The run that published it, while that run is still kept. */
  run_id: string | null;
  /** The number of the version a person restored to make this one; null for a publish. */
  restored_from: number | null;
  consent_state: ConsentState;
  created_at: string;
}

export interface Artifact {
  id: string;
  /** The handle the agent republishes it by; unique per agent and environment. */
  name: string;
  title: string;
  visibility: Visibility;
  owner_user_id: string | null;
  /** Null once the agent that published it is deleted. */
  agent_id: string | null;
  /** The named environment whose runs publish it; null for the default one. */
  environment_id: string | null;
  /** That environment's name, while it exists. */
  environment_name: string | null;
  /** The "anyone with the link" address, when one is on. */
  public_url: string | null;
  /** Whether the current version is bound to saved views of Virtual Tables. */
  live: boolean;
  /** The groups it is shared with, by name (#2124). Only the listing carries it. */
  shared_groups?: string[];
  my_departments?: string[];
  published_at: string;
  current_version: ArtifactVersion | null;
  /**
   * When it was archived, or null. An archived page serves nothing until someone
   * who may edit it restores it; the server shows one only to such a caller.
   */
  archived_at: string | null;
  created_at: string;
  updated_at: string | null;
}

/** The public link's settings, which hold whether or not the link is on. */
interface PublicWorkflow {
  app_version_id: string;
  workflow_id: string;
  workflow_version_id: string;
}

export interface PublicAppExecution extends PublicWorkflow {
  retention_hours: number;
  runs_per_minute: number;
  max_files: number;
  max_mb: number;
  suffixes: string[];
  results: boolean;
}

export interface ArtifactPublicLink {
  execution_choices?: (PublicWorkflow & { name: string; label: string; version: number })[];
  execution?: PublicAppExecution | null;
  expires_at: string | null;
  pinned_version_id: string | null;
  pinned_version: number | null;
  password_protected: boolean;
  view_count: number;
  last_viewed_at: string | null;
  /** The sites allowed to frame the public page, as `https://host` origins. */
  embed_origins: string[];
  /** The address another site puts in an `<iframe>`, while the link is on. */
  embed_url: string | null;
}

/** A page's named query of a table, as an API client sees it: field names only. */
export interface TableBindingInfo {
  /** Absent from older responses, which are a table query. */
  kind?: "table";
  name: string;
  table_id: string;
  fields: string[];
}

/** A page's named query of a workflow's log, as an API client sees it. */
export interface LogBindingInfo {
  kind: "workflow_log";
  name: string;
  workflow_id: string;
  mode: "lines" | "per_day";
}

export type ArtifactBindingInfo = TableBindingInfo | LogBindingInfo;

/**
 * Where the latest version's data stands, for a caller served the latest version -
 * its owner, its editors and the roles that read every table.
 */
export interface ArtifactConsent {
  version: number;
  state: ConsentState;
  /** The digest of its page queries; confirming sends it back. */
  fingerprint: string | null;
  /** Consented without anyone confirming: the same queries, or auto-consent. */
  automatic: boolean;
  /** For an automatic consent, what it reaches that the version before it did not. */
  grown: string[];
  /** For an automatic consent given by an `edit_data` grant, whose grant it was. */
  via: string | null;
  /** The version everyone else is served; null when none is available to them yet. */
  audience_version: number | null;
  /** Whether the audience is served that version's data now. */
  shared: boolean;
  owner_name: string | null;
  withdrawn_at: string | null;
  auto_consent: boolean;
  may_confirm: boolean;
  may_withdraw: boolean;
  may_enable_auto_consent: boolean;
  may_disable_auto_consent: boolean;
}

/** One artifact as its own page reads it: with what the caller may do, decided by the server. */
export interface ArtifactDetail extends Artifact {
  discussion?: "hidden" | "view" | "comment" | "edit";
  can_edit: boolean;
  /** Whether the caller may hand the page to another member: its owner, or an Owner or Admin. */
  may_change_owner: boolean;
  /** Whether the caller may give someone the "including data" level: its owner, or an Owner or Admin. */
  may_grant_edit_data: boolean;
  bindings: ArtifactBindingInfo[];
  /** Whether the caller is told in their inbox when a new version is published. */
  following: boolean;
  public_link: ArtifactPublicLink;
  /** Whether the caller may confirm the page's data for its public link: the owner, or an Owner or Admin. */
  may_confirm_public_data: boolean;
  /** Null for a caller who may not edit the page. */
  public_data: ArtifactPublicData | null;
  /** Null for the page's audience, and when the latest version reads no data. */
  consent: ArtifactConsent | null;
}

/** Why a consented page's data is not shown on its public link, first failing gate first. */
export type PublicDataNotHolding =
  | "switch_off"
  | "no_served_version"
  | "queries_changed"
  | "owner_gone"
  | "owner_membership_changed"
  | "member_consent_missing"
  | "link_expired";

/** Where a page's consent to show its data on the public link stands; editors only. */
export interface ArtifactPublicData {
  /** Whether the organization lets a page's data reach anonymous visitors. */
  switch_on: boolean;
  consented: boolean;
  fingerprint: string | null;
  /** The version the public link serves: pinned, else the audience's. */
  version: number | null;
  by_name: string | null;
  at: string | null;
  /** Whether the public link shows the data now. */
  holds: boolean;
  /** Why it does not, when something is consented; null when it holds or nothing is. */
  not_holding: PublicDataNotHolding | null;
}

/** What confirming a page's data for anyone with its link shares, and with whom. */
export interface ArtifactPublicDataDisclosure {
  switch_on: boolean;
  link_on: boolean;
  password_protected: boolean;
  expires_at: string | null;
  embed_origins: string[];
  version: number | null;
  fingerprint: string | null;
  /** Binds the audience that was shown; confirming sends it back. */
  audience_digest: string;
  /** Whether that version's consent from the owner holds. */
  member_consent: boolean;
  data: ArtifactDisclosure | null;
  confirmable: boolean;
  /** Why confirming would be refused now; null when it would not. */
  problem: string | null;
}

/** A page query in the server's English words - what an agent is told. */
export interface BindingDisclosure {
  /** Absent from older responses, which are a table query. */
  kind?: "table";
  table: string;
  filters: string[];
  sort: string;
  limit: number;
  /** Each field and what it reads - a column, or what a worked-out one is made from. */
  fields: Record<string, string>;
}

/** A filter's operator, as the server names it. */
export type DisclosedOp =
  "eq" | "ne" | "lt" | "lte" | "gt" | "gte" | "contains" | "starts_with" | "in" | "is_null";

export type DisclosedAggregate = "count" | "sum" | "avg" | "min" | "max";

type DisclosedValue = string | number | boolean | null;

/** Where a worked-out column's values come from. */
export interface DisclosedDerivation {
  kind: "formula" | "lookup" | "rollup" | "link";
  /** A formula's input columns, by label. */
  inputs: string[];
  /** The linked table a link, lookup or rollup reads. */
  table: string | null;
  /** The column read there; none for a rollup count, and for a link none means record ids. */
  column: string | null;
  aggregate: DisclosedAggregate | null;
}

/** A page query as structured parts, for the console to put into its own words. */
export interface BindingParts {
  /** Absent from older responses, which are a table query. */
  kind?: "table";
  table: string;
  /** `value` shows a choice by its label; for `is_null`, true means the cell is empty. */
  filters: { column: string; op: DisclosedOp; value: DisclosedValue | DisclosedValue[] }[];
  sort: {
    record_time: "created_at" | "updated_at" | null;
    column: string | null;
    derived: DisclosedDerivation | null;
    direction: "asc" | "desc";
  };
  limit: number;
  fields: {
    name: string;
    column: string;
    type: ColumnTypeName;
    derived: DisclosedDerivation | null;
  }[];
  /** The other tables the query reaches through its links. */
  linked: string[];
}

/** A workflow-log query as structured parts, for the console to put into its own words. */
export interface WorkflowLogParts {
  kind: "workflow_log";
  /** The workflow's name as its owner reads it now. */
  workflow: string;
  /** The step's label; null for every step. */
  step: string | null;
  /** The outcomes a line left by; empty for any. */
  outcomes: string[];
  run: string | null;
  include_test: boolean;
  mode: "lines" | "per_day";
  /** With `lines`: the newest N served. */
  lines: number | null;
  /** With `per_day`: the days counted, and the time zone they are counted in. */
  days: number | null;
  tz: string | null;
}

/** A workflow-log query in the server's English words. */
export interface WorkflowLogDisclosure {
  kind: "workflow_log";
  workflow: string;
  filters: string[];
  reads: string;
}

/** Either kind of page query as parts. */
export type AnyBindingParts = BindingParts | WorkflowLogParts;

/** What confirming a version shares, and with whom - shown before it is confirmed. */
export interface ArtifactDisclosure {
  version: number;
  fingerprint: string | null;
  bindings: Record<string, BindingDisclosure | WorkflowLogDisclosure>;
  /** The same queries as parts, which the console words in the reader's language. */
  parts: Record<string, AnyBindingParts>;
  tables: string[];
  visibility: Visibility;
  /** The addresses of the people the page is shared with. */
  people: string[];
  groups: string[];
  /** The roles that open every page, as role names (`owner`, `admin`, ...). */
  roles: string[];
  /** Why it cannot be confirmed now, in the server's words. */
  problem: string | null;
}

/**
 * A change to the public link's settings. A field left out stays as it is;
 * `null` clears the expiry, the pin or the password.
 */
export interface ArtifactPublicLinkUpdate {
  execution?: PublicAppExecution | null;
  expires_at?: string | null;
  pinned_version_id?: string | null;
  password?: string | null;
  embed_origins?: string[];
}

/** An agent behind at least one artifact the caller may open - the list's filter. */
export interface ArtifactAgent {
  id: string;
  name: string;
  slug: string;
  has_avatar: boolean;
  avatar_color: number | null;
}

export interface ArtifactList {
  items: Artifact[];
  total: number;
}

export interface ArtifactVersionList {
  items: ArtifactVersion[];
  total: number;
}

/** Where a frame loads one version from, and until when that address holds. */
export interface ArtifactView {
  url: string;
  /** Names this load of the page, so its frame knows which messages are its own. */
  nonce: string;
  /** Whether the version is bound to live data. */
  live: boolean;
  /**
   * The page is served with its bindings' data written in, so it has them on
   * load and the console reads nothing for the first one. Only when the view was
   * asked for with data.
   */
  injected: boolean;
  /**
   * The version this viewer is served reads data its owner has not confirmed
   * sharing with them, so every binding is empty. Known when the address is minted,
   * for any viewer.
   */
  awaiting_consent: boolean;
  /** How many bindings the version has. */
  bindings: number;
  expires_at: string;
  version: ArtifactVersion;
  /**
   * This address is the page viewer's, whose frame may ask the console to start
   * the actions below. False for history, thumbnails, public links, embeds, previews.
   */
  actions_enabled: boolean;
  /** The workflows the served version declares that this viewer may run now. */
  actions: ArtifactActionView[];
  /**
   * A public link's or an embed's address of a version that declares a form: its
   * frame may ask the page around it to send values to that form.
   */
  form_enabled?: boolean;
}

/** The input type a workflow's trigger declares for one field. */
export type ActionFieldType =
  | "text"
  | "string_list"
  | "number"
  | "integer"
  | "boolean"
  | "date"
  | "choice"
  /** Files an App task supplies, named by the ids of its inputs (#3712). */
  | "file"
  | "files";

/** One value an action's workflow asks for. */
export interface ArtifactActionField {
  name: string;
  label: string | null;
  type: ActionFieldType;
  required: boolean;
  description: string | null;
  options: string[];
}

/** A declared action the viewer may run now: a workflow, or one of the page's agent's subagents (#3898). */
export interface ProjectFiling {
  project_id: string;
  root: string;
  group_by: string | null;
  layout: "flat" | "separate";
  collision: "timestamp" | "fail";
}

export interface ArtifactActionView {
  destination?: ProjectFiling | null;
  project_name?: string | null;
  /** Absent from a server that predates agent actions: a workflow. */
  kind?: "workflow" | "agent";
  workflow_id: string | null;
  agent_id?: string | null;
  /** The workflow's or the agent's own name - never the page's wording. */
  name: string;
  /** What the page calls it: page copy, shown only as a quote. */
  label: string;
  fields: ArtifactActionField[];
}

/** A run an action started. */
export interface ArtifactActionRunStarted {
  run_id: string;
  status: string;
}

/** How a run a page started stands, as the page may read it. */
export interface ArtifactActionRun {
  status: string;
  finished: boolean;
  /** Waiting for an approval or for someone to look at it. */
  paused: boolean;
  /** Where the console shows the run, set while it is paused. */
  run_path: string | null;
  output_text: string | null;
  output_structured: Record<string, unknown> | null;
  error_message: string | null;
  /** The App task the run was submitted for, if any. */
  task_id?: string | null;
  /** The files the run delivered to its task, by id: never where they are kept. */
  files?: ArtifactActionFile[];
  /** It succeeded and its files are still being saved to its task. */
  delivering?: boolean;
  /** Why its files could not be saved to its task. */
  delivery_error?: string | null;
  /** An agent's run: what it asks its person and waits on (#3898). */
  questions?: ParkedQuestion[];
  /** An agent's run: its own id, which its answers are sent to. */
  agent_run_id?: string | null;
  /** An agent's run: the conversation it works in, one per App task. */
  conversation_id?: string | null;
  /** An agent's run: the existing files it presented, where they are kept. */
  results?: PresentedFile[];
}

/** A delivered file as the page may name it. */
export interface ArtifactActionFile {
  id: string;
  name: string;
  content_type: string;
  size: number;
}

/** What one field of a binding reads now: its column's current label and type. */
export interface BoundField {
  label: string;
  type: ColumnTypeName;
  /** A select column's live choices, by label. */
  options: string[] | null;
  /** `archived` or `missing` when the column no longer serves values. */
  state: "ok" | "archived" | "missing";
}

/** One binding's records for a page load, its query read with the page owner's access. */
export interface BindingData {
  /** Absent from older responses, which are a table query. */
  kind?: "table";
  status: "ok" | "unavailable";
  /** Why it is unavailable; only sent to a viewer who may edit the page. */
  reason: string | null;
  /** With `source_changed`: the column or table that changed; only for an editor. */
  changed?: string | null;
  truncated: boolean;
  /** Which limit left records out. */
  limit: "records" | "bytes" | null;
  count: number;
  fields: Record<string, BoundField>;
  /** Each record as its `id` and every named field; `null` when empty. */
  records: Record<string, unknown>[];
}

/** One workflow-log binding for a page load: its lines, or its counts per day. */
export interface WorkflowLogData {
  kind: "workflow_log";
  status: "ok" | "unavailable";
  /** Why it is unavailable; only sent to a viewer who may edit the page. */
  reason: string | null;
  changed?: string | null;
  truncated: boolean;
  limit: "records" | "bytes" | null;
  /** With lines: how many are served; with `days`: the days. */
  count: number;
  /** With `lines`: `{id, created_at, step, outcome, status, message, run_id}`. */
  records: Record<string, unknown>[] | null;
  /** With `per_day`: every day of the window, oldest first. */
  days: { day: string; counts: Record<string, number> }[] | null;
  total: number | null;
  window_days: number | null;
  tz: string | null;
}

export type AnyBindingData = BindingData | WorkflowLogData;

/** A page version's live data: every binding's query, read as the page's owner. */
export interface ArtifactData {
  bindings: Record<string, AnyBindingData>;
  /**
   * The version asked about is still the current one. False once a newer one
   * was published: every binding is then unavailable, and the console moves to
   * the current version.
   */
  current: boolean;
  read_at: string;
}

/**
 * What a stranger holding the public link receives: the page, or - behind a
 * password - only that one is needed.
 */
export type PublicArtifact =
  | {
      password_required: false;
      interactive_url?: string | null;
      title: string;
      published_at: string;
      view: ArtifactView;
      /** Older servers omit this field; attribution is enabled by default. */
      show_agenticos_attribution?: boolean;
    }
  | { password_required: true; title: null; published_at: null; view: null };

/** An opened public link: the page and nothing that says who made it. */
export type OpenPublicArtifact = Extract<PublicArtifact, { password_required: false }>;

/** What a request to the page's owner asks: see `app/schemas/artifact_share_request.py`. */
export type ShareRequestKind = "audience" | "access" | "version";

export type ShareRequestStatus = "pending" | "approved" | "declined" | "voided";

export type VoidReason = "replaced" | "page_changed" | "owner_changed" | "archived" | "superseded";

/** One person or group an `audience` request asks to share the page with. */
export interface ShareRequestSubject {
  level: "read" | "use" | "edit";
  discussion?: "view" | "comment" | null;
  user_id: string | null;
  email: string | null;
  group_id: string | null;
  group_name: string | null;
}

/** One request, with the names to show it by - never what the page's data holds. */
export interface ArtifactShareRequest {
  id: string;
  artifact_id: string;
  kind: ShareRequestKind;
  status: ShareRequestStatus;
  requester_user_id: string;
  requester_name: string | null;
  version_id: string | null;
  version_number: number | null;
  query_fingerprint: string | null;
  requested_visibility: Visibility | null;
  requested_subjects: ShareRequestSubject[];
  note: string | null;
  void_reason: VoidReason | null;
  decided_by_user_id: string | null;
  decided_at: string | null;
  created_at: string;
  /** Whether the caller may approve or decline it; always false once decided. */
  can_decide: boolean;
}

export interface ArtifactShareRequestList {
  items: ArtifactShareRequest[];
  total: number;
}

/** What a member who cannot open a page is told about the request they filed. */
export interface ArtifactAccessRequested {
  id: string;
  kind: ShareRequestKind;
  status: ShareRequestStatus;
  created_at: string;
  note: string | null;
}

/** The answer to a share a page's guard turned into a request (HTTP 202). */
export interface SharingDeferred {
  status: "requested";
  request_id: string;
  /** Who decides it, by name; null when it has nobody left to. */
  waiting_for: string | null;
}

export type ChangeEffect = "widens" | "narrows" | "neutral";

export type ChangeAspect =
  "table" | "field" | "filter" | "sort" | "limit" | "linked" | "reach" | "log" | "kind";

/** What a change names: a field, a condition, an order, a table or column label, or a limit. */
export type ChangeValue =
  | BindingParts["fields"][number]
  | BindingParts["filters"][number]
  | BindingParts["sort"]
  | WorkflowLogParts
  | string
  | number;

export interface BindingChange {
  aspect: ChangeAspect;
  change: "added" | "removed" | "changed";
  effect: ChangeEffect;
  before: ChangeValue | null;
  after: ChangeValue | null;
}

export interface BindingReview {
  name: string;
  change: "added" | "removed" | "changed";
  effect: ChangeEffect;
  /** An added binding's whole page query, or a removed one's last. */
  parts: AnyBindingParts | null;
  changes: BindingChange[];
}

/** A version's page queries against the version the page's audience is served. */
export interface ArtifactVersionReview {
  version: ArtifactVersion;
  /** The number of the audience's version; null when it is served none yet. */
  compared_to: number | null;
  publisher_name: string | null;
  bindings: BindingReview[];
  unchanged: string[];
  widens: boolean;
  /** Why the words are incomplete: a table nobody can read. */
  problem: string | null;
}

export interface ArtifactThumbnail {
  version_id: string;
  state: "ready" | "unavailable";
  image: string | null;
  retryable?: boolean;
  first_slide?: SlidePage | null;
}
