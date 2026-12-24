/**
 * Types for the agent registry, mirroring the backend's `AgentSpec`.
 *
 * The spec is the contract: the Builder edits it, the API versions it, and a
 * client can export it as YAML into their own repository. Keeping this file a
 * faithful mirror is what stops the Builder from quietly inventing fields the
 * backend will reject at publish.
 */

import type { AttachmentReaderKind } from "./organization";
import type { PromotionOverride } from "@/types/promotion-gate";
import type { SecretRequirement } from "./secrets";
import type { Visibility } from "./sharing";

/** What an agent is for: `agent` for the ones people use, every other kind the platform's own. */
export type AgentKind =
  | "agent"
  | "judge"
  | "drafter"
  | "generator"
  | "classifier"
  | "improver"
  | "extractor"
  | "coverage";

/** A kind only the platform runs. */
export type SystemAgentKind = Exclude<AgentKind, "agent">;

export type AgentStatus = "draft" | "published" | "archived";
export type ApprovalMode = "default" | "required" | "never";

/**
 * A bound skill that does not read its main line's newest version: a main version
 * it stays on (`version`), or a fork it follows (`fork_id`). Exactly one is set.
 */
export interface SkillBindingSpec {
  skill_id: string;
  version?: number | null;
  fork_id?: string | null;
}

/**
 * What one tool is called and how it is described *for this agent*.
 *
 * Both are prompt, not labelling: the description is what the model reads
 * before deciding whether to call the tool, and the name steers it just as
 * hard - `search_refund_policy` gets chosen for questions `search_documents`
 * would be passed over for. An absent key means the value the capability
 * declared in code.
 */
export interface LocalCodingAgent {
  harness: "claude_code" | "codex";
  access: "edit" | "read_only";
}

/** Who sees a tool's calls in chat: everyone, its name and arguments only, or nobody else. */
export type ToolUIVisibility = "public" | "redacted" | "private";

export interface ToolOverride {
  name?: string;
  description?: string;
  /** Absent shows the calls to everyone; the agent's configurers always see them. */
  ui_visibility?: ToolUIVisibility;
}

export interface CapabilityBindingSpec {
  id: string;
  config: Record<string, unknown>;
  /** The default for every tool this capability exposes. */
  approval: ApprovalMode;
  /**
   * Approval for individual tools, keyed by the tool's stable id.
   *
   * A capability is the right unit to switch on; it is the wrong unit to gate.
   * `filesystem` reads and writes, `email` drafts and sends, and holding the
   * safe half for a human is how an approval queue stops being read at all.
   * An id absent here (or mapped to `default`) follows `approval`.
   */
  tool_approval: Record<string, ApprovalMode>;
  /**
   * Renamed and rewritten tools, keyed by the tool's stable id.
   *
   * The id is what both maps key on precisely so a rename cannot move a gate:
   * a tool the model calls by another name is still the tool somebody held for
   * approval.
   */
  tool_overrides: Record<string, ToolOverride>;
  /**
   * Which of the organization's secrets satisfies this capability's
   * requirement, or null when nothing has been chosen.
   *
   * An id, never a value - a spec is exported as YAML into a client's
   * repository. Publishing refuses an id that is missing, belongs to another
   * organization or holds the wrong kind, refuses the absence of one where the
   * capability declares a requirement, and refuses a reference on a capability
   * that consumes none.
   */
  secret_id: string | null;
  enabled: boolean;
}

/** How much of a run its spans carry. `full` is everything; `none` is timing,
 * tokens, cost and tool names but no message text or tool arguments. */
export type TraceContent = "full" | "none";

/** Mirrors `RunReviewerSpec`: a second model that reviews a run while it goes (#2106). */
export interface RunReviewerSpec {
  /** What its corrections are attributed to. `^[a-z0-9][a-z0-9_-]{0,39}$`. */
  name: string;
  /** Null in a draft; publish requires one. */
  model_profile_id: string | null;
  /** What to look for. Empty in a draft; publish requires it. */
  instructions: string;
  /** Review every N model requests. */
  every: number;
  /** How many tokens of the most recent run each review reads. */
  window: number;
}

/** Mirrors `ApprovalReviewerSpec`: a second model that may approve listed gated calls. */
export interface ApprovalReviewerSpec {
  /** What the calls it approves are attributed to. `^[a-z0-9][a-z0-9_-]{0,39}$`. */
  name: string;
  /** Null in a draft; publish requires one. */
  model_profile_id: string | null;
  /** The yes/no risk question; a "no" approves the call. Empty in a draft. */
  question: string;
  /** The tool names, as the agent calls them, whose calls it may approve. */
  tools: string[];
  /** Whether it also reads the recent conversation, not only the call. */
  include_conversation: boolean;
}

/** Mirrors `ToolCallJudgeSpec`: a second model that may refuse tool calls before the gate. */
export interface ToolCallJudgeSpec {
  /** What the calls it refuses are attributed to. `^[a-z0-9][a-z0-9_-]{0,39}$`. */
  name: string;
  /** Null in a draft; publish requires one. */
  model_profile_id: string | null;
  /** The yes/no question; a "yes" refuses the call. Empty in a draft. */
  question: string;
  /** The tool names it judges; null judges every call except tools that only read. */
  tools: string[] | null;
  /** Whether it also reads the recent conversation, not only the call. */
  include_conversation: boolean;
}

/** Mirrors `CodeModeSpec`: many tool calls from one sandboxed script (#2107). */
export interface CodeModeSpec {
  enabled: boolean;
  /** How many tool calls one script may make. */
  max_tool_calls: number;
}

/** Where this agent's traces go, when not to the deployment's own project. */
export interface ObservabilitySpec {
  organization?: string | null;
  project?: string | null;
  /** An organization secret holding a Logfire write token - an id, never a token. */
  token_secret_id?: string | null;
  /** What the agent is called in Logfire; falls back to the agent's name. */
  service_name?: string | null;
  environment?: string | null;
  /** How much each span carries; falls back to `full`. */
  content?: TraceContent | null;
}

/**
 * Which provider and language this agent's speech is transcribed with, where it
 * differs from the organization's, and whether `/chat` dictation uses it. A null
 * field inherits. The provider and model are a pair - both or neither, refused
 * at publish otherwise - and the language stands alone. Written with every key,
 * in this order, and a block at its defaults is written as `null`: the server
 * stores it that way, and the Builder compares the draft as JSON.
 */
export interface SpeechToTextSpec {
  provider: string | null;
  model: string | null;
  /** ISO-639-1; null inherits the organization's, then the engine detects it. */
  language: string | null;
  /**
   * The vault key the pair is sent with: an API key whose purpose is the
   * provider. Set with the pair and only with it; a language-only override
   * keeps the organization's pair and key.
   */
  secret_id: string | null;
  /**
   * Send `/chat` dictation to the provider this block resolves to. Off - and
   * on while no pair or key resolves - the browser's own recognition does it.
   */
  dictation: boolean;
}

/**
 * How an agent holds a spoken conversation (#54): a pick from the realtime
 * catalog and the vault key it is held with. Azure names a `deployment` (free
 * text) and the catalog `base_model` it runs; every other provider names a
 * `model`. Written with all nine keys, in this order, and an all-null block is
 * written as `null`, like `SpeechToTextSpec`.
 */
export interface VoiceSpec {
  provider: string | null;
  model: string | null;
  deployment: string | null;
  base_model: string | null;
  secret_id: string | null;
  /** One of the model's voices; null is its default. */
  voice: string | null;
  /** ISO-639-1; null follows the caller. */
  language: string | null;
  /** The longest call (60-3000 s); null is the organization's. */
  max_call_seconds: number | null;
  /** Extra spoken-style guidance appended in calls. */
  voice_note: string | null;
}

/** `wait` parks an unattended run on approval; `continue` refuses the call and carries on. */
export type UnattendedApproval = "wait" | "continue";

/** The agent's half of the two budget levels; the organization's cap is the other. */
/** Mirrors `LoopGuardSpec`: identical calls in a row, and cycle repeats, that count as a loop. */
export interface LoopGuardSpec {
  enabled: boolean;
  repeats: number;
  cycles: number;
  /** Also catch a loop inside one response; off unless set. */
  within_response?: boolean;
}

export interface BudgetSpec {
  monetary_inputs?: Record<string, import("@/lib/money").CurrencyAmount>;
  monetary_terms?: Record<string, import("@/lib/money").MonetaryTerm>;
  monthly_usd?: number | null;
  /** The share of `monthly_usd` one clock hour of unattended runs may spend; 10 server side. */
  hourly_percent?: number;
}

/**
 * Who one of an agent's alerts reaches.
 *
 * Roles rather than addresses, with `chosen` as the one escape hatch: an
 * audience of user ids goes stale the moment somebody leaves, and a spec is
 * exported to a client's repository - `admins` still means the right people
 * after a reorganisation.
 */
export type AlertAudience = "admins" | "owner" | "initiator" | "chosen";

/**
 * Whether one kind of alert is sent for this agent, and to whom.
 *
 * `user_ids` is read only when `to` includes `chosen`, and the backend refuses
 * the two configurations that silently mail nobody: `chosen` with an empty list,
 * and ids without `chosen`.
 */
export interface AlertSpec {
  enabled: boolean;
  to: AlertAudience[];
  user_ids: string[];
  group_ids?: string[];
}

/**
 * Which of this agent's alerts are sent, and who hears each one.
 *
 * The organization's own monthly cap is deliberately absent. It stops every
 * agent in the organization, its ceiling is set in the organization's settings,
 * and an agent's author cannot raise it - so its alert goes to the
 * administrators and no spec can redirect it.
 */
export interface NotificationSpec {
  budget: AlertSpec;
  approvals: AlertSpec;
  usage: AlertSpec;
}

/**
 * What this agent asks of its model, as far as an author may say so.
 *
 * A small window onto Pydantic AI's `ModelSettings`: the backend refuses every
 * key not listed here, so a control invented in the Builder fails at save
 * rather than at publish.
 *
 * **An absent key means the setting is not sent at all**, which is not the same
 * as sending the provider's default - reasoning models reject `temperature`
 * outright, so an agent whose author never touched it must produce a request
 * with no such key. `undefined`, never `null`: `JSON.stringify` drops the
 * former, and the backend stores what it is given.
 *
 * Reasoning is not here. It is the `thinking` capability, one card down.
 */
export interface ModelSettingsSpec {
  /** 0–2. How varied the answer is; rejected outright by reasoning models. */
  temperature?: number;
  /** 0–1. Nucleus sampling - set this or `temperature`, not both. */
  top_p?: number;
  max_tokens?: number;
  /** Whether the model may call several tools in one step. */
  parallel_tool_calls?: boolean;
  /** Seconds one model request may take before it is abandoned. */
  timeout?: number;
}

/**
 * When a delegation hands control back.
 *
 * `sync` blocks the parent until the delegate answers, `async` starts it and
 * lets the parent carry on, `auto` leaves the choice to the parent's model.
 */
export type DelegationMode = "sync" | "async" | "auto";

/**
 * One published agent this agent may delegate to, pinned to a version.
 *
 * Two ids rather than one, and the second is the point. A reference naming only
 * the agent would let a delegate's behaviour change under a published parent
 * with nothing recording that anything had changed - so a fix to a delegate
 * reaches its callers when somebody says so, which is the guarantee publishing
 * gives everywhere else here.
 *
 * The cost is paid in the Builder: a parent whose delegate has moved on is
 * stale, and staleness nothing surfaces is a bug frozen in place. `pinStatus` in
 * `lib/agent-spec.ts` is what surfaces it.
 */
export interface SubagentRef {
  agent_id: string;
  agent_version_id: string;
  /** Overrides the capability's `mode` for this delegate alone; null follows it. */
  preferred_mode?: DelegationMode | null;
}

/**
 * A specialist defined inside another agent rather than published.
 *
 * An agent in every way except the one that matters: **it is not versioned.** It
 * has no version row, it cannot be pinned, nothing else can reference it, and
 * editing the parent changes it. That is the whole difference from
 * `SubagentRef`, and it is why the Builder presents the two as different things
 * rather than two tabs of one.
 *
 * A typed subset of `AgentSpec` on purpose, using the same
 * `CapabilityBindingSpec` - so one editor serves both and there is no second
 * notion of "agent" for publish validation to miss. `budget`, `notifications`,
 * `observability`, `mcp_servers` and `subagents` are deliberately absent:
 * each only means something for a thing with a version, an owner, or a depth
 * left to spend.
 */
export interface SpecialistSpec {
  /** How the parent's model addresses it. `^[a-zA-Z0-9_-]+$`, at most 64 characters. */
  name: string;
  /** What the parent's model reads when deciding whether to delegate here. */
  description: string;
  instructions: string;
  model_profile_id?: string | null;
  model_settings: ModelSettingsSpec;
  capabilities: CapabilityBindingSpec[];
  collection_ids: string[];
  skill_ids: string[];
  /** Which version of a bound skill it reads, where not main's newest. */
  skill_bindings?: SkillBindingSpec[];
  context_ids: string[];
  max_steps?: number | null;
  preferred_mode?: DelegationMode | null;
}

/**
 * The delegation capability's own configuration: policy, and the specialists.
 *
 * Delegate *references* are not here - they live on `AgentSpec.subagents`, for
 * the same reason `collection_ids` does: a reference to another row in this
 * organization is a property of the agent, and it is what publish validation
 * walks. What is left is policy, plus the inline specialists, which are not
 * references at all.
 */
export interface SubagentsConfig {
  inline: SpecialistSpec[];
  /** Discover current published agents the person running this conversation may use. */
  allow_any_agent: boolean;
  mode: DelegationMode;
  /** Whether the model may invent a specialist mid-run. Off by default. */
  allow_dynamic: boolean;
  max_depth: number;
  max_fanout: number;
  max_result_chars: number;
  /** Capability ids the parent is bound to that its delegates inherit. */
  share_with_delegates: string[];
}

/** One of the organization's MCP connections, used by every run of the agent. */
export interface OrgMcpServerRef {
  account: "organization";
  /** The organization's connection. A personal one is refused at publish. */
  connection_id: string;
  /**
   * Which of the server's tools this agent may call. `null` is every tool the
   * connection allows. Narrowing only: the connection's own allowlist is an
   * administrator's ceiling and the two intersect at run time.
   */
  allowed_tools: string[] | null;
  /**
   * Which tools wait for a person: those not marked read-only, all, or none.
   * Required, as the API always returns it (`writes` when unset): a binding built
   * without it never compares equal to the stored draft, so autosave never settles.
   */
  approval: McpApproval;
  /** Each tool's own approval, over `approval` - see {@link McpToolApproval}. */
  tool_approval?: McpToolApproval;
  /** What people see of each tool's calls - see {@link McpToolVisibility}. */
  tool_ui_visibility?: McpToolVisibility;
}

/** How much of an MCP server's tools wait for a person's approval (#2060). */
export type McpApproval = "writes" | "all" | "none";

/**
 * Approval per tool, keyed by the name the server gives it (#2884): `required`
 * asks first and `never` runs freely, whatever `approval` and the server's
 * read-only hint say. Optional, unlike `approval`, because the API leaves it
 * out while no tool has one, and sorts it by name - so a binding is written
 * the same way for its draft to compare equal to the stored one.
 */
export type McpToolApproval = Record<string, "required" | "never">;

/**
 * What the people using the agent see of each tool's calls, keyed by the name
 * the server gives the tool. A tool not named is public; the API leaves the map
 * out while no tool is hidden and sorts it by name. Only an organization binding
 * holds it: a personal account acts as the person asking.
 */
export type McpToolVisibility = Record<string, Exclude<ToolUIVisibility, "public">>;

/**
 * A service each person reaches through their own account.
 *
 * Names a catalog entry rather than a connection: whose connection answers is
 * decided when the turn runs, from whoever wrote the message. Where nobody did
 * - an API key, the widget, a schedule, an unlinked chat account - the server
 * is absent from that run and the agent is told so; a schedule that acts as its
 * creator is the creator writing (#2027).
 */
export interface PersonalMcpServerRef {
  account: "personal";
  catalog_key: string;
  /** The administrator's ceiling; the person's own connection may narrow further. */
  allowed_tools: string[] | null;
  approval: McpApproval;
  tool_approval?: McpToolApproval;
}

/**
 * This deployment's own MCP server, as whoever the agent runs for (#2063).
 * What the AI Architect operates the platform through.
 */
export interface PlatformMcpServerRef {
  account: "platform";
  allowed_tools: string[] | null;
  approval: McpApproval;
  /** Each tool's own approval, over `approval` - see {@link McpToolApproval}. */
  tool_approval?: McpToolApproval;
}

/** One MCP binding: the organization's connection, each person's own, or the platform's. */
export type McpServerRef = OrgMcpServerRef | PersonalMcpServerRef | PlatformMcpServerRef;

/** A custom variable, written `{{name}}` in an agent's instructions (#2065). */
export interface PromptVariableSpec {
  name: string;
  value: string;
  description?: string | null;
}

/** A system variable, filled in by the platform when a run starts. */
export interface SystemPromptVariable {
  name: string;
  description: string;
  example: string;
}

export type StarterIcon =
  | "message"
  | "compass"
  | "search"
  | "calendar"
  | "mail"
  | "code"
  | "chart"
  | "file"
  | "lightbulb"
  | "check"
  | "globe"
  | "sparkles";
export type StarterIcons = Record<string, StarterIcon>;
export type StarterTitles = Record<string, string>;

/** An agent's own chat attachment reader: built-in, a parser connection, or none. */
export interface AttachmentReaderSpec {
  kind: AttachmentReaderKind;
  /** The document parser connection; set exactly when `kind` is `connection`. */
  connection_id?: string | null;
}

export interface AgentSpec {
  /**
   * Stamped by the server, never authored here.
   *
   * Present on everything the API returns and omitted when creating, so the
   * current version has one definition - in `backend/app/agents/spec.py` - and
   * the next bump is one edit rather than two repositories agreeing by hand.
   * A spec read at version 2 and saved back keeps its 2: re-saving a draft is
   * not the moment to quietly migrate what somebody published.
   */
  spec_version?: number;
  name: string;
  description?: string | null;
  /** The system prompt; `{{name}}` is filled in when each run starts (#2065). */
  instructions: string;
  skip_document_text_companions?: boolean;
  /**
   * What reads documents attached in this agent's chats, instead of the
   * organization's choice. Absent or null follows the organization.
   */
  attachment_reader?: AttachmentReaderSpec | null;
  /** Custom variables the instructions may use. Optional here, always on the wire. */
  variables?: PromptVariableSpec[];
  /** Up to four first messages an empty chat offers. Optional here, always on the wire. */
  starters?: string[];
  show_starters?: boolean;
  starter_icons?: StarterIcons;
  starter_titles?: StarterTitles;
  /** `system`, `user` (the person's own) or an IANA zone, for `{{current_time}}`. */
  time_zone?: string;
  model_profile_id?: string | null;
  model_credential_mode?: "organization" | "personal";
  model_settings: ModelSettingsSpec;
  capabilities: CapabilityBindingSpec[];
  collection_ids: string[];
  skill_ids: string[];
  /** Which version of a bound skill it reads, where not main's newest. */
  skill_bindings?: SkillBindingSpec[];
  context_ids: string[];
  /** App data bindings, not a separate tool capability. */
  table_bindings?: { table_id: string; operations: ("read" | "create" | "update" | "delete")[] }[];
  mcp_servers: McpServerRef[];
  /**
   * Delegates, each pinned to a published version.
   *
   * Optional here, always present on the wire - exactly like `notifications`.
   * The field is defaulted server side, so an agent published before delegation
   * existed reads back with an empty list rather than with nothing; it is
   * optional in this type because `create` does not send one.
   */
  subagents?: SubagentRef[];
  /** Remote A2A agents it may delegate to (#2092). Optional here, always on the wire. */
  external_agents?: ExternalAgentRef[];
  /** Model requests one run may make; null uses the platform default of 100. */
  max_steps?: number | null;
  /**
   * The JSON Schema of the agent's answer, when it answers with data rather than
   * prose - an object of this shape, validated before the run ends. Null or
   * absent is a free-text answer.
   */
  output_schema?: Record<string, unknown> | null;
  /** When a run looping on its tool calls is warned, then stopped; defaulted server side. */
  loop_guard?: LoopGuardSpec;
  /** Second models that review the run while it goes; defaulted to none server side. */
  reviewers?: RunReviewerSpec[];
  /** Absent or null: every gated call waits for a person. */
  approval_reviewer?: ApprovalReviewerSpec | null;
  /** Absent or null: no call is judged before the approval gate. */
  tool_call_judge?: ToolCallJudgeSpec | null;
  /** Whether tools are called from one sandboxed script; defaulted off server side. */
  code_mode?: CodeModeSpec;
  /** What a gated call does in a run nobody follows; absent waits, as before #3959. */
  unattended_approval?: UnattendedApproval;
  budget?: BudgetSpec | null;
  /**
   * Optional here, required on the wire.
   *
   * The API always answers with a full block - the field is defaulted server
   * side, so an agent published before it existed reads back with the shipped
   * defaults rather than with nothing. It is optional in this type because
   * `create` does not send one, exactly like `spec_version`.
   */
  notifications?: NotificationSpec;
  observability?: ObservabilitySpec | null;
  /** Optional here and in `create`; the server answers with `null` for none. */
  speech_to_text?: SpeechToTextSpec | null;
  /** Optional here and in `create`; the server answers with `null` for none. */
  voice?: VoiceSpec | null;
}

/** A remote A2A agent this agent may delegate to, by its registration (#2092). */
export interface ExternalAgentRef {
  external_agent_id: string;
  preferred_mode?: DelegationMode | null;
}

/** The model an agent's published version runs on. Enough to prefill a picker. */
export interface PublishedModel {
  profile_id: string;
  provider: string;
  model: string;
  label: string;
}

export interface Agent {
  is_starter?: boolean;
  setup_required?: boolean;
  id: string;
  slug: string;
  name: string;
  description: string | null;
  status: AgentStatus;
  visibility: Visibility;
  /** The groups it is shared with, by name (#2072). Only the listing carries it. */
  shared_groups?: string[];
  my_departments?: string[];
  owner_user_id: string | null;
  current_version_id: string | null;
  /**
   * Set on an agent the platform seeded and starts itself - `eval_judge` for the
   * default eval judge. Edited and shared like any agent.
   */
  system_key?: string | null;
  /**
   * What the agent is for. Anything but `agent` is a system agent - a judge
   * grading evals, the drafter writing a knowledge gap's missing content: only
   * the platform runs it, so it has no chat, channels or delegation, and the
   * console lists it apart.
   */
  kind?: AgentKind;
  /**
   * The workflow whose step configures this agent, when one does. Such an agent
   * is changed in that step - versioned with the workflow - never here.
   */
  workflow_id?: string | null;
  /** Whether `/api/agents/{id}/avatar` will answer with an image. */
  has_avatar?: boolean;
  /** Chosen default-avatar colour slot (1..10); null/absent is auto from the id. */
  avatar_color?: number | null;
  /**
   * Whether the current caller may run this agent - the floor for creating a
   * trigger, schedule or event on it. Resolved per caller from their role scope
   * and any explicit run grant, so a Viewer granted run on one agent reads true
   * here where the role-level check would say false. Hides create controls; the
   * backend re-checks on every create, so it is not a security boundary.
   */
  can_view_configuration?: boolean;
  /**
   * Whether the published version hides some tool calls from the people using it.
   * Asking about every tool then needs `can_view_configuration`.
   */
  hides_tool_calls?: boolean;
  can_run: boolean;
  /**
   * Whether the current caller may edit this agent - resolved per caller like
   * `can_run`, so an edit grant on one agent reads true where the role check
   * would not. What the agent page's edit controls, testing the draft and stopping
   * an eval run read; the backend re-checks every edit.
   */
  can_edit?: boolean;
  /**
   * Whether the current caller may publish this agent - a version, a rollback, its
   * embeds, exposures and environments. Resolved like `can_edit`, and not the same
   * answer: a Member edits the agents they own but publishes none.
   */
  can_publish?: boolean;
  /** Whether other systems may reach it over A2A, by its agent card (#2092). */
  a2a_enabled?: boolean;
  /** How many members hold an explicit grant. Filled by the listing only. */
  shared_user_count?: number;
  /** Surfaces with an active binding ("slack", "telegram", ...). Listing only. */
  channels?: string[];
  /**
   * Editable, org-local discovery metadata - not part of the versioned spec, so
   * retagging is a cheap row edit like the avatar, never a publish. Optional in
   * this type to match the other listing-filled fields (`channels?`,
   * `shared_user_count?`): the backend always sends them, but a required field
   * here would break every fixture that builds a complete `Agent` and omits the
   * listing-only ones. Render code reads them as `agent.categories ?? []`.
   */
  categories?: string[];
  tags?: string[];
  /**
   * The published version's monthly cap - the one the runner enforces, not
   * the draft's promise. Null for drafts and uncapped agents. Listing only.
   */
  budget_monthly_usd?: number | null;
  /**
   * How many tokens the model this agent publishes on accepts.
   *
   * What a chat draws its context gauge against. The *share* is resolved where
   * the model is known rather than stored with the reading, because the window
   * belongs to whichever model answers next and the chat lets somebody switch
   * that between turns - a share carried over from a 1M-context model reads
   * "50%" for a history that is really at 390% of a 128K one.
   *
   * Null when neither the profile nor the pricing registry could say, and a
   * surface then draws no share at all rather than one against a guess. Listing
   * only.
   */
  context_window_tokens?: number | null;
  /** Explicit window from the published compaction binding. Listing only. */
  compaction_window_override?: number | null;
  /**
   * The model the published version runs on, so the chat's model picker can open
   * showing what the conversation is on and offer a way back after an override.
   * Read off the frozen spec, not the draft; null for a draft agent and when the
   * profile has been deleted. Listing only.
   */
  personal_model_key?: boolean;
  published_model?: PublishedModel | null;
  /** Published interaction feature ids; configuration readers also see other enabled ids. */
  published_capabilities?: string[] | null;
  /**
   * The coding agent the published version runs on the person's own computer, or
   * null when it runs none there; the composer names it. Listing only.
   */
  local_coding_agent?: LocalCodingAgent | null;
  /** A published local workspace requires a folder or whole-computer access. */
  local_workspace?: boolean;
  /**
   * The coding agent the published version runs as a private cloud task on the
   * person's own account, or null; the chat offers to connect that account. Listing only.
   */
  personal_coding_harness?: LocalCodingAgent["harness"] | null;
  /** The published version's first messages, which an empty chat offers. Listing only. */
  starters?: string[];
  show_starters?: boolean;
  starter_icons?: StarterIcons;
  starter_titles?: StarterTitles;
  created_at?: string;
  /**
   * `null` until the row is first updated - `TimestampSchema.updated_at` is
   * `datetime | None`, so the API sends the key with a null rather than omitting
   * it. Typed `string | undefined` before, which made the honest test for "never
   * edited" a type error.
   */
  updated_at?: string | null;
}

export type { AgentCard } from "@/lib/agent-card-api";

export interface AgentDetail extends Agent {
  can_review_shipped_update?: boolean;
  draft_spec: AgentSpec;
  draft_revision: string;
}

export interface AgentDraftUpdate {
  spec: AgentSpec;
  expected_revision: string;
}

export interface AgentDraftDiscard {
  expected_revision: string;
  expected_version_id: string;
}

/**
 * The deployment's agents-per-organization limit, and whether this organization
 * is at it - from `GET /agents/ceiling`. Mirrors the backend `AgentCeiling`.
 */
export interface AgentCeiling {
  /** Agents the deployment allows per organization; null is no limit. */
  limit: number | null;
  /**
   * Agents the organization holds, archived ones excluded - including ones the
   * caller cannot see, which is why it is null unless the caller sees every
   * agent in the organization. Null too when there is no limit.
   */
  held: number | null;
  /** Whether a new agent would be refused for the limit. */
  at_limit: boolean;
}

export interface AgentList {
  items: Agent[];
  total: number;
  /** Every distinct category on the agents the caller may list - the filter's choices. */
  categories: string[];
  /** Every distinct tag on the agents the caller may list. */
  tags: string[];
}

/**
 * One hop of the delegation tree, as `GET /agents/{id}/delegation-tree` answers.
 *
 * `status` says how far the server's walk got: `ok` resolved and `children`
 * holds what the delegate itself delegates to; `restricted` is a delegate the
 * caller may not see - no name, no children, indistinguishable from one that
 * does not exist; `unpinned` is a pin whose version is gone; `cycle` returns to
 * an agent already on this branch and is never expanded; `archived` is a
 * delegate somebody has retired since the pin was published, which every run
 * reaching it is refused for. `truncated` marks a roster a run from this root
 * would never reach.
 */
export interface DelegationTreeNode {
  key: string;
  kind: "delegate" | "specialist";
  status: "ok" | "restricted" | "unpinned" | "cycle" | "archived";
  agent_id: string | null;
  name: string | null;
  mode: DelegationMode | null;
  pinned_version: number | null;
  stale: boolean;
  truncated: boolean;
  children: DelegationTreeNode[];
}

/**
 * The whole delegation tree under one agent's draft, in one response.
 *
 * No `max_depth` / `max_fanout`: the Builder holds the draft those live on and
 * already renders them beside the hub, so a second copy read out of the stored
 * draft would only ever be the half that disagrees.
 */
export interface DelegationTree {
  truncated: boolean;
  nodes: DelegationTreeNode[];
}

/**
 * One binding a named environment answers with a test system instead.
 *
 * `production_id` is the MCP connection or vault key the spec binds; `test_id`
 * is what runs in its place here. Null means the binding is off in this
 * environment - set on purpose, or left behind when the test side was deleted -
 * and never that production answers.
 */
export interface EnvironmentConnection {
  kind: "mcp" | "secret";
  production_id: string;
  test_id: string | null;
}

/** One named environment of an agent, pinned to one published version. */
export interface AgentEnvironment {
  id: string;
  agent_id: string;
  name: string;
  version_id: string;
  /** The version's number, as the history names it. */
  version: number;
  is_default: boolean;
  /**
   * Whether a publish repoints this environment on its own.
   *
   * False - the default - waits to be promoted onto: publishing mints a version
   * and putting it somewhere is a separate decision. True is what a `dev`
   * somebody is iterating in wants, and it is the behaviour publish used to have
   * for the default environment with nothing on screen saying so.
   */
  tracks_latest: boolean;
  /**
   * How many published versions are newer than the one this serves. Zero on the
   * newest, and on one that follows publishes. It is what tells "pinned on
   * purpose" from "forgotten" at a glance.
   */
  behind_by: number;
  /** Which vault key this environment's traces are written with; null = the spec's. */
  logfire_token_secret_id: string | null;
  service_name: string | null;
  /** Bindings this environment answers with test systems. Empty on the default. */
  connections: EnvironmentConnection[];
  /** The eval suites that must pass on a version before this environment takes it. */
  guard_suite_ids: string[];
  created_at: string;
}

export interface AgentEnvironmentList {
  items: AgentEnvironment[];
  total: number;
}

export interface AgentVersion {
  id: string;
  version: number;
  note: string | null;
  published_by_user_id: string | null;
  /**
   * Who published it, resolved server-side.
   *
   * A uuid answers "who changed this" with another question, and that question
   * is the reason a history is read at all. Null means the account has since
   * left the organization - itself an answer worth showing.
   */
  published_by_email?: string | null;
  created_at?: string;
  /** Each promotion of this version past eval suites that had not passed on it. */
  overrides?: PromotionOverride[];
}

/** An agent whose published version pins this one as a delegate. */
export interface AgentCaller {
  agent_id: string;
  name: string;
  /** The pinned version's number; null when that version no longer exists. */
  pinned_version: number | null;
  /** The pin is behind this agent's current version. */
  stale: boolean;
  /** Whether you may republish it - which moving its pin takes. */
  can_publish: boolean;
}

export interface AgentCallerList {
  items: AgentCaller[];
  /** Callers you may not see. A publish never moves them. */
  hidden: number;
}

/** A caller republished with its pin moved onto the version just published. */
export interface CallerUpdated {
  agent_id: string;
  name: string;
  version: number;
}

/** What publishing answers: the new version, and the callers moved onto it. */
export interface AgentPublished extends AgentVersion {
  callers_updated: CallerUpdated[];
}

/** One version with the spec it froze - what a diff is read from. */
export interface AgentVersionDetail extends AgentVersion {
  spec: AgentSpec;
}

export interface AgentVersionList {
  items: AgentVersion[];
  total: number;
}

/** One tool a capability exposes, as the model is offered it. */
export interface CapabilityTool {
  /** Defined in code and never configurable - what both per-tool maps key on. */
  id: string;
  /**
   * The name the model calls, with this agent's override already applied.
   *
   * The API resolves it, so a client never has to merge the binding into the
   * catalog to know what a run will really offer.
   */
  name: string;
  /** The text the model reads before calling it, override applied the same way. */
  description: string;
}

/**
 * One tool as the *model* meets it.
 *
 * `CapabilityTool` carries the summary line, which is what a list needs. This
 * is the rest - the whole docstring the model reads before deciding to call,
 * and the schema of the arguments. Someone rewording a tool for their agent is
 * rewriting against this, and its first sentence is not it.
 */
export interface CapabilityToolContract {
  tool_id: string;
  description: string;
  /** JSON Schema of the arguments, as the model is given them. */
  parameters: ToolParameterSchema;
}

/** One capability an agent can be given, as the picker shows it. */
export interface CapabilityCatalogEntry {
  id: string;
  name: string;
  category: string;
  description: string;
  side_effecting: boolean;
  /**
   * Whether the Builder offers per-tool settings. False where the one tool is the
   * capability itself - the coding agent's - so its approval is the capability's.
   * Absent from an older server, which means offered.
   */
  tool_settings?: boolean;
  scopes: string[];
  /** Empty for a capability that is not tools at all - a guardrail, or instructions. */
  tools: CapabilityTool[];
  /** What each tool above tells the model, in full. Keyed by `tool_id`. */
  contracts: CapabilityToolContract[];
  /** JSON Schema. The configuration form is generated from this, never hand-written. */
  config_schema: JsonSchema | null;
  /**
   * The credential this capability cannot work without, declared as a kind, or
   * null for one that needs none - which is every builtin so far.
   *
   * A binding answers it with `secret_id`. The value itself never reaches the
   * catalog, the spec or the model; only the agent runner ever reads one.
   */
  requires_secret: SecretRequirement | null;
  /**
   * How it takes part in a voice call (#54): `live` on the call's own model,
   * `hand_off` in the agent's text model the call hands a task to - the Voice
   * card lists those - and `never` not at all.
   */
  voice: "live" | "hand_off" | "never";
  /**
   * How the starter agent (the AgenticOS template) binds this capability,
   * or null where it does not. Marked Recommended, and what a new agent starts with.
   */
  recommended: CapabilityBindingSpec | null;
}

export interface CapabilityCatalog {
  items: CapabilityCatalogEntry[];
  total: number;
}

/**
 * A JSON Schema node as a tool's arguments arrive.
 *
 * Wider than `JsonSchema` on purpose: that one is the subset the generated
 * forms can render controls for, and it is allowed to stay small because
 * anything it cannot render is a capability config nobody can fill in. Tool
 * arguments come from a Python signature and are only ever read, so they carry
 * `$ref`, nested `anyOf` and arrays of models that no form has to handle.
 */
export interface ToolParameterSchema {
  type?: string;
  title?: string;
  description?: string;
  properties?: Record<string, ToolParameterSchema>;
  required?: string[];
  items?: ToolParameterSchema;
  anyOf?: ToolParameterSchema[];
  enum?: unknown[];
  $ref?: string;
}

/** The subset of JSON Schema the generated forms understand. */
export interface JsonSchema {
  "x-integration-provider"?: "google" | "microsoft" | "slack" | "imap" | "odoo";
  type?: string;
  title?: string;
  description?: string;
  properties?: Record<string, JsonSchemaProperty>;
  required?: string[];
}

export interface JsonSchemaProperty {
  type?: string | string[];
  title?: string;
  description?: string;
  default?: unknown;
  /** The value schema of a map field, as Pydantic writes a `dict[str, int]`. */
  additionalProperties?: JsonSchemaProperty;
  minimum?: number;
  maximum?: number;
  "x-percent"?: boolean;
  maxLength?: number;
  enum?: unknown[];
  /**
   * The single value this field may take - a Pydantic `Literal` of one, which
   * is how every secret payload carries its own `kind`. A control for it could
   * only ever be wrong, so the form omits it and the caller supplies it.
   */
  const?: unknown;
  /**
   * JSON Schema's `format`. Only `password` is acted on: Pydantic stamps it
   * onto every `SecretStr`, which is exactly the set of fields that must be
   * masked while they are typed.
   */
  format?: string;
  /**
   * What each enum value is called in a picker, keyed by the value.
   *
   * An extension keyword, because JSON Schema has none for this. Emitted by a
   * capability's `config_schema` through Pydantic's `json_schema_extra`, and
   * there rather than in a table here for the same reason `description` is:
   * `clear_tool_results` in a dropdown says nothing, and a label kept on this
   * side outlives the value it was written for without anyone noticing.
   */
  "x-enum-labels"?: Record<string, string>;
  /** Help for the selected option, kept out of the menu label. */
  "x-enum-descriptions"?: Record<string, string>;
  /**
   * Whether this string is paragraphs rather than a value.
   *
   * An extension keyword, like `x-enum-labels`: Pydantic has no notion of
   * multiline, and a one-line box for a prompt is a field nobody can read what
   * they are editing in.
   */
  "x-multiline"?: boolean;
  /**
   * Whether this string is a plain multi-line value - a raw textarea, not the
   * Markdown editor `x-multiline` gets.
   *
   * A connector marks it on its `CONFIG_MODEL` field through Pydantic's
   * `json_schema_extra`, the way a capability marks a multiline prompt, so a
   * connector's plain config box is not mistaken for prose and dressed with a
   * Markdown toolbar. Exclusive with `x-multiline`.
   */
  "x-textarea"?: boolean;
  /**
   * A grey hint shown while a string or number field is empty, never stored.
   *
   * Also connector-only: a connector's config default is a placeholder rather
   * than an authoritative value - its effective default is resolved server-side
   * (an S3 region falls back to the credential's) - so it arrives here instead
   * of on `default`, which `SchemaForm` would otherwise render as the value.
   */
  "x-placeholder"?: string;
  /**
   * A description shown on hover over the label instead of under the field:
   * set by a form for one that only says the label again.
   */
  "x-hint"?: string;
  /**
   * Values a field suggests without restricting itself to them.
   *
   * The open counterpart of `enum`: the backend validates a plain string, so the
   * form offers these and still accepts anything else. `x-enum-labels` names them.
   */
  "x-suggestions"?: string[];
  /**
   * Whether this field is folded under "Advanced settings" (#2070).
   *
   * A capability marks limits, cache lifetimes, prompts and tuning this way
   * through `json_schema_extra`, so the form shows the decisions that change
   * what an agent does first and the rest a click away.
   */
  "x-advanced"?: boolean;
  /**
   * A control the form draws for a value that is a reference rather than text:
   * `model-profile` is one of the organization's model profiles, chosen from
   * the same picker the Builder uses for the agent's own model.
   */
  "x-widget"?:
    | "model-profile"
    | "browser-connection"
    | "computer-environment"
    | "coding-environment"
    | "tool-budgets";
  /**
   * The choices an enum offers for each value of another field of the form -
   * the coding agent's models, which depend on its harness. A choice the other
   * field no longer allows is cleared when that field changes.
   */
  "x-enum-when"?: {
    field: string;
    choices: Record<string, string[]>;
    unless?: { field: string; equals: string[] };
  };
  /**
   * Show this field only while another field of the same form holds one of
   * these values - a proxy's address under "Through a proxy" and nowhere else.
   * Hidden is not cleared: switching back finds what was typed.
   */
  "x-visible-when"?: { field: string; equals: string[] };
  /** Empty built-in CDP uses an app-owned sandboxd browser, resolved on Start. */
  "x-managed-browser"?: boolean;
  /**
   * What a `list[...]` holds. Only `{"type": "string"}` is rendered; anything
   * else is the richer editor the generated form deliberately does not grow.
   */
  items?: { type?: string; enum?: unknown[] };
  /** A `Literal | None` arrives as branches, one carrying the values. */
  anyOf?: {
    type?: string;
    enum?: unknown[];
    format?: string;
    items?: { type?: string; enum?: unknown[] };
    "x-enum-labels"?: Record<string, string>;
    /** Help for the selected option, kept out of the menu label. */
    "x-enum-descriptions"?: Record<string, string>;
  }[];
}

/** An agent using a skill, a context file or a knowledge base, as a listing names it. */
export interface AgentUsage {
  id: string;
  name: string;
  slug?: string;
  has_avatar?: boolean;
  avatar_color?: number | null;
}
