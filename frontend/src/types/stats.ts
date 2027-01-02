/**
 * Types for GET /stats/usage and GET /ratings/summary - the dashboard's numbers.
 *
 * One composed response on purpose: the cards reading it share one query, one
 * loading state and one failure. A `group_by` request is a different question
 * about the same window and fills only its own section, leaving the composed
 * blocks null - which is why they are typed nullable.
 */

import type { RunStatus } from "./runs";

export type UsageScope = "org" | "own";

export interface DayCount {
  date: string;
  runs: number;
  completed: number;
  /** Of `completed`, the runs whose answer is only partial. */
  partial?: number;
  /** A serialised Decimal. Display only - never arithmetic. */
  cost_usd: string;
}

/** One step of a timeline: the runs that started in it. Mirrors `TimeBucket`. */
export interface TimeBucket {
  /** ISO timestamp, UTC. */
  start: string;
  runs: number;
  completed: number;
  /** Of `completed`, the runs whose answer is only partial. */
  partial?: number;
  /** Failed, ran out of budget or were stopped in a loop. */
  failed?: number;
  /** A serialised Decimal. Display only - never arithmetic. */
  cost_usd: string;
}

/**
 * The window's runs at a step the server chose for how much there is - minutes
 * for one afternoon, weeks for a quarter. Dense: empty steps carry zeroes.
 */
export interface Timeline {
  step_seconds: number;
  buckets: TimeBucket[];
}

export interface SurfaceCount {
  surface: string;
  /** What the runs are called, as on a run. */
  surface_name: string;
  runs: number;
}

export interface AgentCount {
  agent_id: string;
  name: string;
  runs: number;
}

export interface StatusCount {
  status: RunStatus;
  runs: number;
}

export interface ModelCount {
  /** Null when the run recorded no label - its own row, never folded into a model. */
  model_label: string | null;
  /** Which provider served it; one model through two providers is two rows. */
  provider: string | null;
  runs: number;
  /** Tool calls of these runs whose malformed arguments were repaired, not retried. */
  tool_args_repaired?: number;
}

export interface LatencyMs {
  /** Null when nothing in the window finished - distinct from a fast zero. */
  p50: number | null;
  p95: number | null;
}

export interface ActiveUsers {
  active: number;
  total_members: number;
}

export interface ProviderCost {
  provider: string | null;
  /** Serialised Decimal - never parse into a float for arithmetic. */
  cost_usd: string;
}

export interface CostBlock {
  /**
   * Serialised Decimals. `period_usd` is the whole bill and the parts below sum
   * to it; the calendar month-to-date figure still lives on GET /spend.
   */
  period_usd: string;
  previous_period_usd: string;
  model_usd: string;
  /** What eval runs and their judge cost: inside the bill, outside `model_usd`. */
  eval_usd: string;
  /** What the authoring assistant cost proposing improvements: named apart from evals. */
  authoring_usd?: string;
  /** What the platform spent on its own to look after people. No run counts it. */
  background_usd: string;
  /** Zero at scope=own: a document is indexed by a worker, for nobody. */
  ingestion_usd: string;
  /** Everything but the indexing, evals and platform work too, by who was paid. */
  by_provider: ProviderCost[];
}

export interface VersionUsageRow {
  /** Null id with a null number is "a deleted version" - kept, the runs happened. */
  agent_version_id: string | null;
  version: number | null;
  runs: number;
  completed_runs: number;
  /** Of `completed_runs`, those whose answer is only part of what was asked. */
  partial_runs?: number;
  p95_ms: number | null;
  avg_cost_usd: string | null;
  like_count: number;
  rating_count: number;
}

export interface PersonUsageRow {
  user_id: string;
  email: string;
  full_name: string | null;
  /** What they ran themselves. */
  runs: number;
  /** What ran in their name without them; `cost_usd` is the cost of both. */
  automatic_runs: number;
  /** Serialised Decimals - never parse into a float for arithmetic. */
  cost_usd: string;
  /** What the platform spent on its own for them, on top of `cost_usd`. */
  background_usd: string;
  /** Null for somebody who cost money in the window without using an agent. */
  last_run_at: string | null;
}

/** Everybody the window cost money who used no agent in it, however few rows came back. */
export interface PeopleWithoutUse {
  people: number;
  /** Serialised Decimal. Display only - never arithmetic. */
  cost_usd: string;
}

export interface UsageStats {
  from: string;
  to: string;
  scope: UsageScope;
  total_runs: number | null;
  previous_total_runs: number | null;
  /** The first run this filter counts, however far outside the window; null when there never was one. */
  first_run_at?: string | null;
  by_day: DayCount[] | null;
  timeline: Timeline | null;
  by_surface: SurfaceCount[] | null;
  by_agent: AgentCount[] | null;
  /**
   * For the whole organization only: agents in use whether or not a run of theirs is
   * counted, because somebody's watch runs on them or the platform works under their name.
   */
  agents_on_duty: string[] | null;
  by_status: StatusCount[] | null;
  /**
   * Of the runs counted `completed`, those whose answer is only part of what was
   * asked. They stay in the `completed` count, so the statuses still sum to the
   * total; a card showing clean completions subtracts them.
   */
  partial_runs?: number | null;
  by_model: ModelCount[] | null;
  latency_ms: LatencyMs | null;
  cost: CostBlock | null;
  /** scope=org only. */
  active_users: ActiveUsers | null;
  /** scope=own only: the caller's runs parked on somebody's decision. */
  pending_approvals: number | null;
  /** One person's window only: agent work in their name that they did not start themselves. */
  automatic_runs?: number | null;
  /** group_by=version only. */
  agent_id: string | null;
  by_version: VersionUsageRow[] | null;
  /** group_by=user only, capped by the request's limit. */
  by_user: PersonUsageRow[] | null;
  /** group_by=user only. */
  people_without_use: PeopleWithoutUse | null;
  /** group_by=hour only. Sparse: a slot nobody ran in is absent. */
  by_hour: HourCount[] | null;
}

export interface HourCount {
  /** Postgres' `dow`, so 0 is Sunday. */
  weekday: number;
  hour: number;
  runs: number;
}

export interface RatingsByDay {
  date: string;
  likes: number;
  dislikes: number;
}

/** Same bones as the admin summary so the chart ports, plus the window envelope. */
export interface RatingsSummary {
  from: string;
  to: string;
  scope: UsageScope;
  total_ratings: number;
  like_count: number;
  dislike_count: number;
  average_rating: number;
  with_comments: number;
  /** Sparse - days nobody rated are absent. */
  ratings_by_day: RatingsByDay[];
  /** Thumbs per surface the answer was given on - web, slack and the rest (#2084). */
  ratings_by_surface?: SurfaceRatings[];
}

export interface SurfaceRatings {
  surface: string;
  /** What the rated runs are called, as on a run. */
  surface_name: string;
  likes: number;
  dislikes: number;
}

/** One agent with something to look at in a window - counts only. Mirrors `AgentAttention`. */
export interface AgentAttention {
  agent_id: string;
  name: string;
  rated_down: number;
  failed_runs: number;
  failing_suites: number;
  /** Whether the reader may edit the agent, a grant included - where Improve is offered. */
  can_edit: boolean;
}

export interface AgentAttentionList {
  from: string;
  to: string;
  items: AgentAttention[];
}
