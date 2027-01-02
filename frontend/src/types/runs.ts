import type { RawSteerSender } from "@/lib/conversation-to-chat";
import type { ReactionGroup, ToolUIVisibilityStamp } from "./chat";
import type { ChatPerson } from "./conversation";

/** Types for run history, approvals and the cost dashboard. */

export type RunStatus =
  | "running"
  | "completed"
  | "failed"
  | "cancelled"
  | "awaiting_approval"
  /** Parked on an agent's question its person left unanswered (#2064). */
  | "awaiting_answer"
  | "budget_exceeded"
  | "guardrail_blocked"
  /** Stopped for looping on its tool calls after it was warned (#2086). */
  | "loop_stopped";

/**
 * Why a completed run's answer is only part of what was asked. Stored on a run
 * that completed and on nothing else; absent means the answer is whole.
 */
export type PartialReason = "request_limit" | "tool_calls_limit" | "goal_unmet" | "unverified";

/** Which eval run and case one agent run answered. */
export interface EvalCaseLink {
  eval_run_id: string;
  agent_id: string;
  case_id: string;
  dataset_name: string;
  case_input: string;
  /** The run is the judge grading the case, not the agent answering it. */
  graded: boolean;
}

/** One call as Activity shows it: every connection of it, summed (#54). */
export interface VoiceChain {
  /** 1, plus one per reconnect. */
  connections: number;
  seconds: number;
  /** A decimal string, like `cost_usd`. */
  cost_usd: string;
}

/** Whose work a run was, as Activity's Source filter asks. */
export type RunSource = "conversation" | "person" | "evaluation" | "system" | "platform_work";

/**
 * Which of the platform's own jobs a run of platform work did. `watch_check` is only a
 * check that found nothing, and `other` a run that no job put its name on.
 */
export type PlatformWorkKind =
  | "daily_briefing"
  | "memory_maintenance"
  | "channel_decision"
  | "follow_ups"
  | "watch_check"
  | "other";

/** Which platform agent a run was, and where its work is read. */
export interface RunOrigin {
  kind: "grader" | "improve" | "knowledge_gaps" | "test_questions" | "key_drafts" | "key_coverage";
  agent_name: string;
  /** The agent an assistant request was about. */
  agent_id?: string | null;
  improvement_id?: string | null;
  topic_id?: string | null;
  knowledge_base_id?: string | null;
  dataset_id?: string | null;
}

export interface AgentRun {
  /** Exact routine fire; absent on legacy runs. */
  routine_activation_id?: string | null;
  id: string;
  agent_id: string;
  /**
   * The server posts this run's continuation to the chat it was asked in, so the
   * console must not resume it too.
   */
  continues_in_chat?: boolean;
  agent_version_id: string | null;
  user_id: string | null;
  /** The routine that fired this run; absent where the listing predates it. */
  trigger_id?: string | null;
  /** Publisher authority is distinct from the actual channel sender. */
  initiated_by_publisher_fallback?: boolean | null;
  asked_in_chat?: {
    platform: string;
    name: string;
    bot_name: string | null;
    handle?: string | null;
  } | null;
  surface: string;
  /**
   * What the run is called on screen. Its surface, except for work on the `proactive`
   * one: `watch_check`, `channel_reply` or `platform_work`.
   */
  surface_name: string;
  /** The platform role that did this run when no agent's instructions ran (#2575). */
  system_role?: string | null;
  status: RunStatus;
  model_label: string | null;
  /**
   * The vendor the model actually ran at, as the provider catalog spells it -
   * what the table keys a brand mark on. `model_label` names the profile; a
   * repointed profile can change vendor under the same label. Null for runs
   * recorded before it was tracked.
   */
  provider: string | null;
  input_tokens: number;
  output_tokens: number;
  /** Of `input_tokens`, those read from the provider's cache (#2170). */
  cache_read_tokens?: number;
  /** Of `input_tokens`, those written to the provider's cache (#2170). */
  cache_write_tokens?: number;
  /** Serialised Decimal - never parse into a float for arithmetic. */
  cost_usd: string;
  /** True when a model in this run had no price; the cost is a floor. */
  cost_is_partial: boolean;
  /** Set on a completed run whose answer is only part of what was asked. */
  partial_reason?: PartialReason | null;
  /** A watch's check that read its source, answered in full and had nothing for anybody. */
  found_nothing?: boolean;
  /** Tool calls whose malformed JSON arguments were repaired rather than retried. */
  tool_args_repaired?: number;
  /**
   * Why the answer did not reach the person: `window_no_template` or
   * `window_template_failed` today. A string, so a later value is still readable.
   */
  undelivered_reason?: string | null;
  logfire_trace_id: string | null;
  /**
   * Where this run's trace can be read, resolved server-side. Sent on the
   * single-run read only - a list of fifty runs has no use for fifty trace
   * links - and null when nothing was tracing or nowhere is configured to
   * link to.
   */
  logfire_url?: string | null;
  /**
   * The runs either side of this one in its own conversation, by start time,
   * stepping over platform work unless it waits for a person's decision.
   * Sent on the single-run read only, like `logfire_url`; null at the thread's
   * edge, on a run that never started, and on a run with no conversation
   * behind it - an API call has no neighbours to step to.
   */
  prev_run_id?: string | null;
  next_run_id?: string | null;
  /**
   * The eval run and case this run answered, or graded for a judge's run -
   * only when the caller may see the dataset. Such a run keeps no conversation.
   */
  eval_case?: EvalCaseLink | null;
  /** The skills the run opened or read, at their versions; only the single-run read sends it. */
  skills_used?: RunSkillUse[];
  /** What came of the run, reported after it ended; on the single-run read only. */
  outcomes?: RunOutcome[];
  /** For a platform agent's run - the judge, the assistant, the knowledge-gap and case helpers. */
  origin?: RunOrigin | null;
  /**
   * One line of what the run was asked: its first user turn, the eval case's
   * question, or what a watch's check looks for, when the reader may view the
   * agent's configuration. Sent on the listing; null for any other run with no
   * conversation.
   */
  preview?: string | null;
  error: string | null;
  /**
   * Whether an assistant answer this run produced was rated down by anybody -
   * what run history draws a 👎 on, and the same fact `?rated=down` filters on.
   *
   * A rating hangs off a message and a message names its run, so a run older
   * than that stamping reads `false`. The backend computes it on the run reads;
   * it is `false` on any surface that does not, never absent.
   */
  down_rated: boolean;
  /** From the Builder's test panel, or a workflow step tried on its cases; optional on surfaces that predate it. */
  is_test?: boolean;
  /**
   * The thread the run ran inside, or null when it ran with no conversation -
   * an API call, a resumed run. `AgentRunRead` has carried it all along; the
   * run table reads it to offer the chat behind a run (#765).
   */
  conversation_id: string | null;
  /** `voice` for a call, `text` for everything typed (#54). */
  modality: "text" | "voice";
  /**
   * For a voice run on the run list: every connection of the call, summed - a
   * reconnect's run continues the call and is not listed on its own. Null for
   * text runs and on every other read.
   */
  voice_chain: VoiceChain | null;
  started_at: string | null;
  ended_at: string | null;
  /**
   * The run this one was delegated from, or null for a run somebody started.
   *
   * The two must not be read the same way. Every run shares one spend ledger,
   * so a parent's `cost_usd` already contains its children's - a page that
   * interleaves them has a cost column nobody can add up, next to a
   * month-to-date figure that correctly counts the parent once. `GET /runs`
   * therefore lists only top-level runs unless `parent_run_id` asks for one
   * run's delegations, and this is how a row from that answer says so.
   */
  parent_run_id: string | null;
  /**
   * Which delegation produced this run - the `task_id` its `subagent_*` frames
   * carried, so a panel in a transcript and a row here are visibly one thing.
   *
   * Null whenever `parent_run_id` is: deleting a parent orphans the child, and
   * the backend withholds a handle whose transcript went with the parent rather
   * than sending one that reaches nothing.
   */
  subagent_task_id: string | null;
}

export interface AgentRunList {
  items: AgentRun[];
  total: number;
  /** Null on a list that was not asked to leave platform work out. */
  background_left_out?: RunsLeftOut | null;
}

/** The platform work a run list leaves out, narrowed by the same filters as its rows. */
export interface RunsLeftOut {
  run_count: number;
  /** Serialised Decimal, as on a run. */
  cost_usd: string;
  /** How many of them could not be fully priced: with any, the cost is a floor. */
  partial_run_count: number;
}

/**
 * One turn of a run's transcript, as `GET /runs/{run_id}/transcript` returns it.
 *
 * The wire is `MessageRead` plus the ratings, and has been all along - this
 * type under-declared it for months, which is why the run detail could only
 * ever show role and content while the steps, the reasoning and the tool calls
 * sat unread in the response. Declared structurally compatible with the
 * conversation reader's `RawMessage`, so the run timeline replays a turn with
 * the same machinery a reopened chat does.
 *
 * `user_rating` is the reading caller's own thumb (`1`/`-1`/absent),
 * `rating_count` the aggregate; `rating_comment` is the free text left with a
 * thumb down, which is the highest-signal half - a rating with words is a
 * complaint you can act on.
 */
export interface RunTranscriptMessage {
  id: string;
  role: string;
  content: string;
  created_at?: string;
  /**
   * The run that produced this turn. What tells the focused run's own turns
   * from the rest of the thread when the transcript is read conversation-wide.
   */
  run_id?: string | null;
  /** The member who asked; absent where none did, or where the reader may not see members. */
  sender?: ChatPerson | null;
  /** The account that asked has since been deleted. */
  sender_gone?: boolean;
  /** The channel account that asked, as `AgentRun.asked_in_chat` names it. Unverified. */
  asked_in_chat?: AgentRun["asked_in_chat"];
  /** Somebody who is not signed in asked, through a public surface. */
  asked_by_visitor?: boolean;
  /** Reasoning trace, assistant turns only. */
  thinking?: string | null;
  /**
   * The turn's timeline in the order it happened - text, reasoning and tool
   * entries interleaved. Null on a user turn and on an assistant turn written
   * before it was recorded, which is the signal to reconstruct an order from
   * `content`, `thinking` and `tool_calls` instead.
   */
  parts?:
    | {
        type: "text" | "thinking" | "tool" | "ask_user" | "steer";
        text?: string | null;
        tool_call_id?: string | null;
        question?: string | null;
        answer?: string | null;
        asked_by?: string | null;
      }[]
    | null;
  /** Who wrote each `steer` entry of `parts`, in their order. */
  steered_by?: RawSteerSender[] | null;
  tool_calls?:
    | {
        tool_call_id: string;
        tool_name: string;
        args: Record<string, unknown>;
        result?: unknown;
        status: string;
      }[]
    | null;
  /**
   * The files that arrived with this turn, as `MessageRead.files` carries them.
   *
   * Declared here because they were being dropped: the wire has sent them since
   * attachments existed - the repository eager-loads them on every transcript
   * read - and the run detail rendered a question whose document was invisible,
   * which is the one thing an operator asking "what did the model actually get"
   * most needs to see.
   */
  files?: { id: string; filename: string; mime_type: string; file_type: string }[] | null;
  /** Which model answered this turn. A thread can change model between turns. */
  model_name?: string | null;
  /** The frozen spec's version number, where a published agent answered. */
  agent_version?: number | null;
  /**
   * How the run behind this turn ended, so a half-written answer from a
   * cancelled run does not read as a complete one.
   */
  run_status?: string | null;
  /** What this turn cost. Absent means not recorded, never free. */
  input_tokens?: number | null;
  output_tokens?: number | null;
  /** Serialised Decimal - a string on the wire, because money is `Numeric`. */
  cost_usd?: string | null;
  /** True when a model in this turn had no price entry: the figure is a floor. */
  cost_is_partial?: boolean | null;
  /** Tokens the history sent with this turn occupied, after any compaction. */
  context_used_tokens?: number | null;
  /** The current reader's own rating: 1 (up), -1 (down), or absent for none. */
  user_rating?: number | null;
  /** Aggregate counts across everyone who rated this answer. */
  rating_count?: { likes: number; dislikes: number } | null;
  /** The free-text comment left with a thumb down, when there was one. */
  rating_comment?: string | null;
  /** The emoji people put on the turn in the chat - social, never a rating. */
  reactions?: ReactionGroup[] | null;
}

/**
 * A run's recorded turns, newest question first.
 *
 * `conversation_id` is null for a run with no conversation behind it - an HTTP
 * API call, a resumed run - which is what lets the surface say "nothing was
 * recorded" rather than draw an empty transcript.
 */
export interface RunTranscript {
  run_id: string;
  conversation_id: string | null;
  items: RunTranscriptMessage[];
  total: number;
}

/**
 * One tool as the provider was told about it.
 *
 * The description is the half that decides behaviour and the half readable
 * nowhere else in the product: an agent that never calls a tool it has is
 * usually an agent whose tool describes itself badly.
 */
export type ToolVisibility = "visible" | "deferred" | "withheld" | "via_history";

export interface ManifestTool {
  visibility?: ToolVisibility | null;
  name: string;
  description: string | null;
  parameters_json_schema: Record<string, unknown>;
  /** `function`, or `output` for the tool carrying a structured answer. */
  kind: string;
}

/** One model request the run made, and what it cost in time. */
export interface ManifestRequest {
  tool_counts?: Record<ToolVisibility, number> | null;
  visible_tool_names?: string[] | null;
  index: number;
  started_at: string | null;
  duration_ms: number;
  model: string | null;
  /** How much history it carried - the size a long run is really paying for. */
  message_count: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens?: number | null;
  /** What the model asked to call next. Empty on the request that answered. */
  tool_calls: string[];
  finish_reason: string | null;
  /** The exception class, where the request raised - never its message. */
  failed: string | null;
  /** `bust` when its cached prompt prefix collapsed early, `expired` when past retention (#2109). */
  cache?: "bust" | "expired" | null;
  /** Of the prefix earlier requests cached, the tokens it did not read back. */
  cache_missed_tokens: number;
  /** Estimated tokens the pack action took out of this request's tool results. */
  packed_tokens?: number;
  /** The run's request step it answered; absent or null on older recordings. */
  step?: number | null;
  /** Which attempt at that step, from 1. */
  attempt?: number;
  /** A later attempt at the same step replaced this response. */
  replaced?: boolean;
  /** `incomplete` when the stream ended before the provider's final event. */
  state?: "complete" | "incomplete" | "suspended" | "interrupted" | null;
  /** What a fallback or a retry tried before this response, in order. */
  failed_attempts?: ManifestAttempt[];
}

/** An earlier attempt at a request that a fallback or a retry moved on from. */
export interface ManifestAttempt {
  model: string;
  provider: string | null;
  outcome: "error" | "rejected";
  /** The exception class - never its message. */
  error: string | null;
  duration_ms: number;
}

/**
 * What a run handed its model, as `GET /runs/{run_id}/manifest` answers it.
 *
 * Recorded from the wire as the run happened rather than reconstructed from the
 * spec afterwards: the prompt the model saw is the spec's text plus the
 * platform's plus a binding's plus the bound skills', and the tool list is the
 * registry plus the organization's MCP servers minus whatever tool search hid.
 *
 * A run that never reached a model has none, and the endpoint answers 404 -
 * which is why the surface reading this must tell that from a failed request.
 */
export interface RunManifest {
  configuration_redacted?: boolean;
  tool_search?: {
    strategy: string;
    max_results: number;
    defer_capabilities: boolean;
    defer_mcp_servers: boolean;
    exclude_capabilities: string[];
    exclude_mcp_servers: string[];
    exclude_tools: string[];
  } | null;
  run_id: string;
  recorded_at: string;
  instructions: string | null;
  system_prompts: string[];
  tools: ManifestTool[];
  settings: Record<string, unknown>;
  requests: ManifestRequest[];
  /** The last request's messages, dumped - what the model saw at the end. */
  messages: Record<string, unknown>[];
  /** Recorded standalone exchanges, including the final model response. */
  transcript?: Record<string, unknown>[];
  /** Each correction a run reviewer sent, and who sent it (#2106). */
  reviews?: ManifestReview[];
  /** Each `run_code` script code mode ran, and the calls it made (#2107). */
  code_runs?: ManifestCodeRun[];
  /** Whether the record was trimmed to fit its size ceiling. */
  truncated: boolean;
}

/** One correction a run reviewer sent while the run went. */
export interface ManifestReview {
  reviewer: string;
  /** The model request the review read up to. */
  after_request: number;
  steer: string;
}

/** One script code mode ran. */
export interface ManifestCodeRun {
  tool_call_id: string;
  code: string;
  calls: {
    tool_call_id?: string;
    tool: string;
    args: string;
    /** `held`, `replayed` and `divergent`: an isolated run answered it without running it. */
    status: "returned" | "failed" | "awaiting_approval" | "held" | "replayed" | "divergent";
    /** Why a `held` call was not run: `writes`, `external` or `needs_approval`. */
    reason?: string | null;
  }[];
  /** Calls past the ones listed - a script that loops can make thousands. */
  omitted_calls?: number;
}

export interface ToolApproval {
  /** A page request continues only in its original frame, never by resuming the agent run. */
  mcp_app_tool_call_id?: string | null;
  mcp_app_requester_id?: string | null;
  mcp_app_consumed_at?: string | null;
  id: string;
  run_id: string;
  /**
   * The server posts this run's continuation to the chat it was asked in, so the
   * console must not resume it too.
   */
  continues_in_chat?: boolean;
  /**
   * The chat account that asked, for a run an unlinked person started in a chat. It
   * ran as the binding's publisher or as the agent itself, so `triggered_by_*` are
   * null. Unverified: the name is what the account's owner typed.
   */
  asked_in_chat?: {
    platform: string;
    name: string;
    bot_name: string | null;
    /** The masked number or the username the account is known by, beside the unverified name. */
    handle?: string | null;
  } | null;
  /** Whose *run* this is - the agent the queue is scoped by, never who is acting. */
  agent_id: string;
  /**
   * Whose run this is, as something readable.
   *
   * Optional because a decision returns the approval itself rather than the queue's
   * projection of it, and that response carries no joined names.
   */
  agent_name?: string | null;
  tool_id: string;
  /** Shown in full: approving a tool name without its arguments is a rubber stamp. */
  tool_args: Record<string, unknown>;
  /**
   * The stable id the capability declares the tool under. `tool_id` is the name the
   * model called, which a binding may have renamed, so the row's sentence is looked
   * up by this. Null for a tool no capability owns, and on rows parked before it
   * was stored.
   */
  capability_tool_id?: string | null;
  /**
   * The ids in `tool_args` as names, resolved as the run's person when the call was
   * parked - what the row's sentence is written from. Null for a tool nobody
   * describes, or a call whose description failed.
   */
  context?: Record<string, string> | null;
  /**
   * The call quotes its run - the fact `share_memory` would share, or the two
   * versions of one `correct_memory` would change - and the reader may not see
   * that run, so the quoted keys were left out of `context` and `tool_args`.
   */
  content_hidden?: boolean;
  /**
   * Only a person's answer to this call could let it run. With `content_hidden`
   * the server refuses an approval from this reader, so only Reject is offered.
   */
  always_asks?: boolean;
  /** One of the platform's own tools, as the platform binding marked it - never by its name. */
  platform_call?: boolean;
  /**
   * Whether the server would accept an approval from this reader. False with
   * `content_hidden` on a call that always asks, and for a platform call that
   * always asks on somebody else's run: only that run's person may approve it.
   */
  may_approve?: boolean;
  /**
   * Who may approve it: holders of `approvals:decide`, only the person the run acts
   * for, or either. Absent on the row a decision returns.
   */
  approvable_by?: "approvers" | "person" | "person_or_approvers" | null;
  /** When the call is refused and its run ends if nobody decided; null when neither applies. */
  expires_at?: string | null;
  /**
   * Which of a service's accounts the call acts as - a labelled connection, or one of
   * several accounts on one service. Null where there is nothing to tell apart.
   */
  account?: string | null;
  /**
   * Who started the run this call belongs to.
   *
   * Not on the approval itself - an approval belongs to a run and a run belongs to a
   * person. Null for a run nobody started as themselves: an embedded widget's visitor
   * is anonymous.
   */
  triggered_by_user_id?: string | null;
  triggered_by_email?: string | null;
  /** Who decided, for the record view. A bare UUID is not an accountability trail. */
  decided_by_email?: string | null;
  /**
   * Which delegate is asking, when the call came from inside a delegation.
   *
   * Null means the run's own agent asked directly. A delegate's gated tool reaches
   * the parent's approval channel, so without this the row says `send_email` and
   * not who is sending it - and a queue of tool names with no actor is one people
   * approve blind.
   */
  subagent_name: string | null;
  /**
   * That delegate's own agent, for a link to it.
   *
   * Null for an inline specialist, which is defined inside its parent's spec and has
   * no agent of its own. So a name with no id is not a published agent, and must not
   * be shown as one.
   */
  subagent_agent_id: string | null;
  status: "pending" | "approved" | "rejected" | "expired";
  decided_by_user_id: string | null;
  decided_at: string | null;
  /**
   * How it was decided, which is a different question from what was decided.
   * `click` is somebody reading the arguments and pressing a button; `standing`
   * is a conversation that had waived approvals in advance, by the account
   * `decided_by_user_id` names. Both are `approved` (#925). `plan` is that
   * person's click on a plan that listed this exact call (#3904). `reviewer` is
   * the agent's approval reviewer, a second model, with no person deciding.
   * `judge` is the agent's tool-call judge refusing the call before anybody was
   * asked; such a row is always `rejected`.
   */
  decided_via: "click" | "standing" | "plan" | "reviewer" | "judge";
  /** The approval reviewer that approved the call, when `decided_via` is `reviewer`. */
  decided_by_reviewer?: string | null;
  /** The tool-call judge that refused the call, when `decided_via` is `judge`. */
  decided_by_judge?: string | null;
  /** The plan approval this call ran under, when `decided_via` is `plan`. */
  plan_approval_id?: string | null;
  note: string | null;
  created_at?: string;
}

export interface ApprovalList {
  items: ToolApproval[];
  total: number;
}

/**
 * One agent's line on the Spend tab.
 *
 * Three cost figures with three different names, which is the rule this row follows:
 * a number needing a different denominator needs a different word, never the same
 * word with different arithmetic. `cost_usd` is what this agent's runs in the window
 * cost, top-level runs only, so the rows add up to the bill; `background_usd` is the
 * part of it that was platform work; `month_to_date_usd` is its own calendar month
 * with delegated runs *included*, because that is the spend its cap is a cap on.
 */
export interface CostByAgent {
  agent_id: string;
  /** Its handle, which is what the generated face beside the row is drawn from. */
  agent_slug: string;
  /** The agent's name. Null only on the usage email's rows, which group by model. */
  agent_name: string | null;
  /** The face the agent was given. Older servers do not say. */
  agent_has_avatar?: boolean;
  agent_avatar_color?: number | null;
  /** The model, on the usage email's per-model rows only. Null on the Spend tab. */
  model_label: string | null;
  cost_usd: string;
  run_count: number;
  /** How many of those runs had a model with no price: the cost is a floor by that much. */
  partial_run_count: number;
  /**
   * How much of the three figures above was platform work: inside them, never on top.
   * Older servers do not say.
   */
  background_usd?: string;
  background_run_count?: number;
  background_partial_run_count?: number;
  /**
   * Delegated runs and platform work included, and always the calendar month whatever
   * window the tab shows.
   */
  month_to_date_usd: string | null;
  /**
   * The cap in the published spec, or null for an agent that sets none. Null with the
   * month above in one group's answer: both hold everybody's runs.
   */
  monthly_cap_usd: string | null;
}

/** One UTC day's spend - `GET /spend` sends only the days that had runs. */
export interface CostByDay {
  /** `YYYY-MM-DD`. */
  day: string;
  cost_usd: string;
  run_count: number;
}

/** One model provider's share of the bill. */
export interface CostByProvider {
  /** Null for runs recorded before this was tracked - shown as such, never folded in. */
  provider: string | null;
  cost_usd: string;
  run_count: number;
}

/** One stored key's share. `label` is null once the key has been deleted. */
export interface CostByKey {
  /** The vault secret spend was attributed to; null once it has been deleted. */
  secret_id: string | null;
  label: string | null;
  cost_usd: string;
  run_count: number;
}

/** One kind of platform work, and what it cost. */
export interface CostByPlatformWork {
  kind: PlatformWorkKind;
  cost_usd: string;
  run_count: number;
  /** How many of those runs had no full price, which makes the cost a floor. */
  partial_run_count: number;
}

export interface CostSummary {
  /**
   * How many days the rolling window covered, or null once `from`/`to` made it
   * explicit.
   *
   * Nullable because `GET /spend` answers `None` whenever `from` was given: a
   * range and a count of days are two answers to one question, and the route
   * sends only the one that was asked for. Typed as `number` it read as always
   * present, so a caption built from it would render the default over a range
   * that is nothing like it - and nothing would have pointed at the line.
   */
  period_days: number | null;
  /** Where the window starts, however it was chosen - `from`, or `days` ago. */
  from_date: string;
  /** Where it ends, or null for "up to now". */
  to_date: string | null;
  /**
   * Calendar-aligned, so it can be reconciled against an invoice. Null in one group's
   * answer: it is the whole organization's.
   */
  month_to_date_usd: string | null;
  /** Organization ledger total. Older servers only expose the per-agent rows. */
  window_cost_usd?: string;
  /** Included in the total at calendar-month granularity after retention. */
  window_retained_usd?: string;
  /**
   * How many of the window's runs ran on a model with no price. The breakdowns
   * are a floor by exactly this many, and the Spend tab says so once at the top.
   */
  partial_run_count: number;
  by_agent: CostByAgent[];
  /** What each vendor was paid - the question an invoice arrives with. */
  by_provider: CostByProvider[];
  /** Which key it went through, which is how a leaked or misused one is found. */
  by_key: CostByKey[];
  /** What platform work was made of. An older server's answer, or a saved one, has none. */
  by_platform_work?: CostByPlatformWork[];
  /** Spend per UTC day over the window - days with no runs are absent. */
  by_day: CostByDay[];
  /** Prompt-cache busts and expiries per agent and model, most busts first (#2109). */
  cache_by_agent_model: CacheByAgentModel[];
}

/**
 * One agent on one model, over the Spend tab's window: how often its cached
 * prompt prefix collapsed. A *bust* moved while the provider should still have
 * held it, and was billed at the full input rate; an *expiry* had outlived the
 * provider's retention.
 */
export interface CacheByAgentModel {
  agent_id: string;
  agent_slug: string;
  agent_name: string;
  /** The face the agent was given. Older servers do not say. */
  agent_has_avatar?: boolean;
  agent_avatar_color?: number | null;
  model_label: string | null;
  busts: number;
  expiries: number;
  /** Tokens earlier requests had cached that these did not read back. */
  missed_tokens: number;
  /** Runs with at least one bust or expiry. */
  run_count: number;
}

/**
 * What `POST /runs/{id}/resume` answers with.
 *
 * The continuation itself, not an acknowledgement: resuming *executes* the agent,
 * so `output` is what it said after the approval - and it comes back over HTTP to
 * whoever asked, never over the conversation's WebSocket. A caller that discards
 * this leaves the reply nowhere, which is what made an approval look like it had
 * done nothing until the page was reloaded.
 */
/** A tool call a resumed run is now waiting on. */
export interface ParkedCall {
  can_remember?: boolean;
  subagent_name?: string | null;
  subagent_agent_id?: string | null;
  id: string;
  tool_call_id: string | null;
  tool_name: string;
  tool_args: Record<string, unknown>;
  /** The tool's stable id, as `ToolApproval.capability_tool_id` carries it. */
  capability_tool_id?: string | null;
  /** The arguments' ids as names, as `ToolApproval.context` carries them. */
  context?: Record<string, string> | null;
  account?: string | null;
  /** As `ToolApproval.content_hidden`. */
  content_hidden?: boolean;
  /** As `ToolApproval.always_asks`. */
  always_asks?: boolean;
  /** As `ToolApproval.platform_call`. */
  platform_call?: boolean;
  /** Whether the caller may answer this call at all. */
  may_decide?: boolean;
  /** As `ToolApproval.may_approve`. */
  may_approve?: boolean;
  /** The one person whose answer this call waits for, when nobody else's will do. */
  waits_for?: ChatPerson | null;
}

/** One tool call an execution of a run made, and what came back from it. */
export interface RunStep {
  tool_id?: string | null;
  presentation_kind?: "draft" | "generic" | "platform" | null;
  /** Set when the agent hides this call from people who may not configure it. */
  ui_visibility?: ToolUIVisibilityStamp | null;
  tool_call_id: string;
  tool_name: string;
  args: Record<string, unknown>;
  /** Null on the call the run has parked on - it has not run yet. */
  result: string | null;
}

/** What a call the run had already made finally returned. */
export interface SettledCall {
  tool_call_id: string;
  result: string;
}

export interface SettledDelegation {
  task_id: string;
  status: RunStatus;
}

export interface ResumedRun {
  /** Published delegates settled independently of the parent continuation. */
  delegations?: SettledDelegation[];
  run_id: string;
  /** The run goes on in the chat it was asked in, which also gets its answer. */
  continues_in_chat?: boolean;
  output: string;
  status: RunStatus;
  /**
   * What the continuation called, in order.
   *
   * The only account of it there is. A resume executes the agent inside the HTTP
   * request rather than on the socket this conversation streams, so no `tool_call`
   * frame arrives for any of it - and a client drawing only `output` showed the
   * approved call finishing and nothing after it. Approving a command appeared to
   * do nothing, and the next approval request arrived for a step that had never
   * been drawn.
   */
  steps?: RunStep[];
  /**
   * What the run is waiting on *now*, empty unless it parked again.
   *
   * A resume runs the agent, and the agent can reach a second gated call. The
   * continuation runs over HTTP rather than this conversation's socket, so no
   * `tool_approval_required` frame arrives for it - this is the only place the new
   * calls can come from, and without it the panel closed on a run that was still
   * blocked and could no longer be decided from here.
   */
  /**
   * What the calls this execution inherited returned - on a resume, the very call
   * somebody approved.
   *
   * Not in `steps`: it was made by the execution that parked, so the caller has
   * already drawn its step and this updates it. Drawing it again would put the
   * same command in the turn twice.
   */
  settled?: SettledCall[];
  parked?: ParkedCall[];
  /** The questions the run is now waiting on its person to answer, if it asked again. */
  questions?: ParkedQuestion[];
  /** Serialised Decimal - never parse into a float for arithmetic. */
  cost_usd?: string | null;
  /**
   * Whether `cost_usd` is a floor rather than the whole of it.
   *
   * A resumed turn draws its cost from here, so without it a continuation would
   * report an exact-looking figure where the parked half reported a caveat.
   */
  cost_is_partial?: boolean | null;
  input_tokens: number;
  output_tokens: number;
  /** Of `input_tokens`, those read from the provider's cache. */
  cache_read_tokens?: number;
  /** Of `input_tokens`, those written to the provider's cache. */
  cache_write_tokens?: number;
}

/** One question as the server carries it, before the card's own shape (#2064). */
export interface WireQuestion {
  multiline?: boolean;
  initial_value?: string;
  allow_empty?: boolean;
  max_answer_length?: number;
  question: string;
  header?: string | null;
  options?: {
    label: string;
    description?: string | null;
    label_key?: "runtimeApprovePlan" | "runtimeRejectPlan" | "runtimeYes" | "runtimeNo";
  }[];
  multi_select?: boolean;
  min_selections?: number;
  max_selections?: number;
  allow_custom: boolean;
}

/** An agent's question a run is waiting on its person to answer (#2064). */
export interface ParkedQuestion {
  tool_call_id: string;
  questions: WireQuestion[];
}

/** A skill a run opened or read, at the version it was served. */
export interface RunOutcome {
  id: string;
  run_id: string;
  agent_id: string;
  label: string;
  verdict: "good" | "bad" | "neutral";
  /** A decimal, as a string. */
  value: string | null;
  note: string | null;
  source: "api" | "tool";
  reported_by_user_id: string | null;
  observed_at: string;
  created_at: string;
}

export interface RunSkillUse {
  skill_id: string;
  name: string;
  /** The version's number on its line; null where none is known. */
  version: number | null;
  /** The fork that version is on; null on main. */
  fork: string | null;
  /** It opened the skill, rather than only reading one of its files. */
  loaded: boolean;
}

/** A live chat's correlated acknowledgement for a parked question answer. */
export type RunAnswerResult =
  | { request_id: string; result: ResumedRun }
  | {
      request_id: string;
      error: {
        status: number;
        message: string;
        code: string;
        details: Record<string, unknown> | null;
      };
    };
