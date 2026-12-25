/** The authoring assistant: what it was asked, what it proposed, and the decisions on it. */

import type { ArtifactScan } from "./artifact-scan";

export type AuthoringKind = "improve" | "verify";
export type AuthoringStatus = "queued" | "running" | "completed" | "failed";
export type HunkStatus = "pending" | "accepted" | "dismissed";

/**
 * Why a background step stopped on one of the platform's own refusals. The last six
 * name only the kind of refusal; the stored English sentence holds the specifics.
 */
export type StepFailure =
  | "system_agent_not_seeded"
  | "system_agent_missing"
  | "system_agent_unpublished"
  | "system_agent_archived"
  | "system_agent_no_access"
  | "system_agent_no_model"
  | "system_agent_failed"
  | "only_anonymised"
  | "all_evidence"
  | "no_scorer"
  | "no_reruns"
  | "evidence_too_large"
  | "budget"
  | "not_found"
  | "not_allowed"
  | "changed"
  | "run_failed"
  | "refused"
  | "failed";

/** Why an assistant request failed, as the code beside its English `error`. */
export type AuthoringFailure =
  | StepFailure
  | "no_runs_view"
  | "evidence_erased"
  | "no_edit_agent"
  | "agent_gone"
  | "no_published_version"
  | "skill_gone"
  | "no_edit_skill"
  | "session_moved_on"
  | "conflicts_unanswered"
  | "session_stopped"
  | "context_gone"
  | "no_edit_context"
  | "unknown_skill_use"
  | "hidden_characters"
  | "no_evidence"
  | "key_revoked"
  | "not_a_member"
  | "unexpected"
  | "stalled"
  | "withdrawn";

export interface AuthoringStart {
  helper_settings?: { model_profile_id: string | null; instructions: string | null };
  improver_agent_id?: string | null;
  kind: AuthoringKind;
  window_days: number;
}

export interface AuthoringEstimate {
  runs: number;
  rated_down: number;
  calls: number;
  estimate_usd: string;
  affordable: boolean;
  /** `no_evidence` or `no_draft_change` when it cannot start. */
  reason: string | null;
}

export interface VerifyFinding {
  verdict: "supports" | "risk" | "removed";
  text: string;
  /** The line of the edit the finding is about, as the edit has it; empty for none. */
  edit?: string;
  /** Why the line it named was cleared - it is not part of the edit. */
  edit_refused?: Rejection;
  /** `quote` is absent for a reader without `runs:view`. */
  evidence: { run_id: string; quote?: string }[];
  evidence_dropped: number;
}

export interface AuthoringRequest {
  improver_agent_id?: string | null;
  id: string;
  kind: AuthoringKind;
  target: "agent" | "skill" | "context";
  agent_id: string | null;
  skill_id: string | null;
  context_id?: string | null;
  status: AuthoringStatus;
  /** Why it failed, in English; `error_code` says it in a form the console words. */
  error: string | null;
  /** Null on a request that failed before codes were recorded. */
  error_code?: AuthoringFailure | null;
  /** The counts `error` names: `runs` for `unknown_skill_use`. */
  error_params?: Record<string, number> | null;
  estimate_usd: string;
  cost_usd: string;
  run_ids: string[];
  window_days: number;
  evidence: { runs?: number; rated_down?: number; problem_answers?: number };
  report: {
    summary?: string;
    expected_effect?: string;
    findings?: VerifyFinding[];
    proposed?: number;
    recorded?: number;
    /** How many proposed changes nothing recorded, by why. */
    dropped?: Partial<Record<Rejection, number>>;
    /** The first of them, in the model's words without the quotes they cite. */
    rejected?: RejectedChange[];
    rejected_more?: number;
    /** A context file or skill body it proposed that reads as the one already there. */
    no_change?: boolean;
  } | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

/** Why a change the assistant proposed was not recorded - the server's own names. */
export type Rejection =
  | "unanchored"
  | "ambiguous_anchor"
  | "no_change"
  | "unknown_tool"
  | "invalid_tool_change"
  | "hidden_characters"
  | "not_a_target"
  | "operation"
  | "loosens_approval"
  | "weakens_protection"
  | "unknown_capability"
  | "invalid_config"
  | "does_not_apply"
  | "reaches_network"
  | "not_grantable"
  | "dismissed_before"
  | "unsupported"
  | "edit_not_in_diff"
  | "superseded"
  | "insufficient_evidence"
  | "copies_skill"
  | "duplicates_skill"
  | "unknown_skill"
  | "skill_not_used";

export interface RejectedChange {
  kind:
    "instructions" | "tool_override" | "spec_field" | "create_skill" | "finding" | "skill_problem";
  reason: Rejection;
  /** The skill a person created from this idea, once they have. */
  skill_id?: string;
  /** A new-skill idea a person dismissed instead of creating. */
  dismissed?: boolean;
  /**
   * The change as proposed: passages, a tool's new text, a field's path and value,
   * or a verify finding's verdict, text and the line it named.
   */
  change: {
    old_text?: string;
    new_text?: string;
    after?: string;
    capability_id?: string;
    tool_id?: string;
    name?: string | null;
    description?: string | null;
    path?: string;
    op?: string;
    value?: FieldValue;
    rationale?: string;
    verdict?: VerifyFinding["verdict"];
    text?: string;
    edit?: string;
    /** A new skill's procedure, and how many distinct answers it was drawn from. */
    content?: string;
    answers?: number;
    /** A skill problem's skill, as the improver named it, and what it found wrong. */
    skill?: string;
    problem?: string;
  };
}

/** A new skill an idea proposed, as the person creates it. */
export interface ProposedSkill {
  name: string;
  description: string;
  content: string;
}

export interface EvidenceItem {
  run_id: string;
  /** Absent for a reader without `runs:view`. */
  quote: string | null;
  /** The label the improver read the run under; absent on evidence kept before labels. */
  source?: "test_question" | "conversation" | null;
  number?: number | null;
}

/** Where an evidence run came from, as the Improve wizard's evidence lists it. */
export interface EvidenceSource {
  conversation_id: string | null;
  kind: "chat" | "train_eval";
  question: string | null;
}

/** A JSON value a field change reads or writes. */
export type FieldValue =
  string | number | boolean | null | FieldValue[] | { [key: string]: FieldValue };

/**
 * One thing a change gives the agent access to. `tools` are a capability's
 * tools that write, or the MCP tools newly allowed - none for every tool the
 * server offers.
 */
export interface AccessAdded {
  kind: "capability" | "collection" | "context" | "mcp_tools";
  id: string;
  tools: string[];
}

/**
 * What a field change does beyond its value: for a model, its cost measured on
 * recent runs; for anything it adds, what that is and the tools among it that write.
 */
export interface FieldEffect {
  /** For a change of model: what one recent run would cost on each, as decimals. */
  runs?: number;
  rough?: boolean;
  cost_per_run_before?: string | null;
  cost_per_run_after?: string | null;
  /** Tools the change makes reachable that write; an eval holds them back. */
  writes?: string[];
  /** What the change gives the agent access to, each tool that writes asking for approval. */
  adds?: AccessAdded[];
}

export interface Hunk {
  id: string;
  kind:
    | "instructions"
    | "tool_override"
    | "spec_field"
    | "create_skill"
    | "skill_body"
    | "skill_description";
  origin: AuthoringKind;
  status: HunkStatus;
  old_text: string;
  new_text: string;
  accepted_text: string | null;
  /** A person's rewording of the change before it is tested; null keeps the proposed text. */
  edited_text?: string | null;
  context_before: string;
  context_after: string;
  capability_id: string | null;
  tool_id: string | null;
  base_name: string | null;
  base_description: string | null;
  new_name: string | null;
  new_description: string | null;
  /** A field change: its path in the spec, and what it does there. */
  path: string | null;
  op: "set" | "add" | "remove" | null;
  base_value: FieldValue;
  new_value: FieldValue;
  accepted_value: FieldValue;
  effect: FieldEffect | null;
  /** Names of the models, collections, context files and servers it refers to. */
  names: Record<string, string>;
  /** Why Accept is refused for now: `check_first`, `check_outdated`, `inconclusive`, `regression` or `crashed`. */
  blocked:
    | "check_first"
    | "check_outdated"
    | "inconclusive"
    | "regression"
    | "crashed"
    | "create_skill_permission"
    | null;
  expected_effect: string;
  rationale: string;
  evidence: EvidenceItem[];
  evidence_dropped: number;
  /** Evidence from agents the reader may not see, counted rather than shown. */
  evidence_hidden: number;
  /** Pending: still fits the draft. Accepted: Undo still can. */
  applies: boolean;
  decided_at: string | null;
  /** The text Accept would write quotes a credential: shown redacted, and Accept is refused. */
  contains_credential?: boolean;
}

export interface SuggestionBatch {
  id: string;
  agent_id: string;
  status: "open" | "superseded" | "published";
  expected_effect: string;
  request_id: string | null;
  hunks: Hunk[];
  check_eval_run_ids: string[];
  created_at: string;
}

export interface AgentAuthoring {
  has_evidence?: boolean | null;
  batch: SuggestionBatch | null;
  latest: AuthoringRequest | null;
  verify: AuthoringRequest | null;
}

export interface HunkDecision {
  action: "accept" | "dismiss" | "undo";
  text?: string;
  /** A field change's value, edited before accepting. */
  value?: FieldValue;
}

/** A check names a dataset, or an eval suite whose dataset and environment it runs. */
export interface ProposalCheck {
  dataset_id?: string;
  suite_id?: string;
  dataset_version?: number;
  environment_id?: string;
  agent_id?: string;
  proposal_id?: string;
}

/** One skill or context file with changes waiting, and how many. */
export interface FileWaiting {
  id: string;
  name: string;
  changes: number;
}

export interface AuthoringWaiting {
  agents: {
    agent_id: string;
    name: string;
    instructions: number;
    tools: number;
    fields?: number;
  }[];
  /** Changes on `skill_files`, and new skills proposed from nothing. */
  skills: number;
  contexts?: number;
  skill_files?: FileWaiting[];
  context_files?: FileWaiting[];
}

/** A context file change the assistant proposed, beside the file as it stands. */
export interface ContextChange {
  id: string;
  context_id: string;
  context_name: string;
  description: string | null;
  content: string;
  current_description: string | null;
  current_content: string;
  status: "pending" | "applied" | "discarded";
  decided_by_user_id: string | null;
  decided_at: string | null;
  /** The file changed since the proposal was written; Apply refuses it. */
  stale: boolean;
  /** The proposed text quotes a credential: shown redacted, and Apply and Check refuse it. */
  contains_credential?: boolean;
  rationale: string;
  evidence: EvidenceItem[];
  evidence_dropped: number;
  expected_effect: string;
  authoring_request_id: string | null;
  /** The agents that read the file, as far as the reader may see them. */
  used_by: { id: string; name: string }[];
  /** Raised each time a new run rewrites the pending proposal; a decision names it. */
  revision: number;
  /** The agents whose served version reads the file - where applying goes live at once. */
  reaches: ReachedAgent[];
  /** Agents it also reaches that the reader may not see. */
  reaches_hidden: number;
  /** Attack-pattern findings in a pending change, for a reader who may apply it. */
  scan?: ArtifactScan | null;
  created_at: string;
  updated_at: string | null;
}

export interface ContextChangeList {
  items: ContextChange[];
  total: number;
}

/**
 * An agent a change to a context file or skill reaches the moment it is applied,
 * and what checks it: suites by name for a reader of runs, counted for anybody else.
 */
export interface ReachedAgent {
  id: string;
  name: string;
  slug?: string | null;
  has_avatar?: boolean;
  avatar_color?: number | null;
  /** Where it goes live for the agent. */
  environments: string[];
  /** The eval suites applying it queues. */
  runs_now: string[];
  runs_now_count: number;
  /** Guards of those environments that do not run on a change: they check it at the next promotion. */
  at_promotion: string[];
  at_promotion_count: number;
}
