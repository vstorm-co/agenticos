/**
 * What a run list is asked, and how the question goes on the wire.
 *
 * Activity shows one set of runs three times - as rows, as the count on its tab and
 * as a CSV file. All three are built here, so a filter cannot narrow two of them and
 * miss the third.
 */

import { periodEnd, periodStart, type Period } from "@/lib/dashboard/period";
import { chosenGroup, runStatusQuery, type RunFilters } from "@/lib/runs/filter-params";
import type { PlatformWorkKind, RunSource, RunStatus } from "@/types/runs";

/** One question to `GET /runs`: only what is set narrows it. */
export interface RunListQuery {
  startedFrom?: string;
  startedTo?: string;
  orderBy?: "started_at" | "duration" | "cost" | "tokens";
  descending?: boolean;
  /** Runs with an answer somebody rated this way. */
  rated?: "down" | "up";
  /** Narrows to these statuses - `failed,budget_exceeded` is "the problems". */
  statuses?: RunStatus[];
  /** `true` adds the partial answers to the statuses, or lists them alone; `false` leaves them out. */
  partial?: boolean;
  surface?: string;
  /**
   * Conversations, the ones a person started themselves, an agent answering evals, a
   * platform agent's own work, or platform work.
   */
  source?: RunSource;
  /** Only the platform work that was this job. */
  platformWorkKind?: PlatformWorkKind;
  /**
   * `false` leaves out platform work, where the question is what an agent is
   * doing. A run waiting for a decision is listed either way.
   */
  includeBackground?: boolean;
  /**
   * `false` leaves out what one agent did as another's delegate. A list of every agent
   * never holds it.
   */
  includeDelegated?: boolean;
  /** Voice calls or text runs; a call is one row, however often it reconnected. */
  modality?: "text" | "voice";
  /** The model as the run recorded it - the dashboard's bars count these. */
  modelLabel?: string;
  /** Who the run ran as. */
  userId?: string;
  /** Runs of the people who are in this group today. */
  groupId?: string;
  /** Narrow to one conversation, or to a routine across its execution chats. */
  conversationId?: string;
  triggerId?: string;
  /** The frozen spec the run executed - "did v4 behave better than v3", as rows. */
  agentVersionId?: string;
  /** Only test runs from the Builder's panel (true), only the rest (false). */
  isTest?: boolean;
  /** Rows to skip - the pager's, always a multiple of the page size. */
  skip?: number;
}

/**
 * The runs Activity shows: its filters over its window, with platform work or without it,
 * and with one agent's delegated runs or without them.
 */
export function activityQuery(
  filters: RunFilters,
  period: Period,
  platformWorkShown: boolean,
  delegatedShown = true,
): RunListQuery {
  return {
    startedFrom: periodStart(period),
    startedTo: periodEnd(period),
    ...runStatusQuery(filters.status),
    rated: filters.rated === "all" ? undefined : filters.rated,
    surface: filters.surface === "all" ? undefined : filters.surface,
    source: filters.source === "all" ? undefined : filters.source,
    platformWorkKind: filters.work === "all" ? undefined : filters.work,
    modality: filters.modality === "all" ? undefined : filters.modality,
    modelLabel: filters.model === "all" ? undefined : filters.model,
    userId: filters.userId === "all" ? undefined : filters.userId,
    groupId: chosenGroup(filters),
    agentVersionId: filters.versionId === "all" ? undefined : filters.versionId,
    isTest: filters.test === "all" ? undefined : filters.test === "only",
    includeBackground: platformWorkShown ? undefined : false,
    includeDelegated: delegatedShown ? undefined : false,
  };
}

/**
 * The question in the route's own parameter names, which `GET /runs/export` shares.
 *
 * Only a departure from the server's defaults is written: newest first is its order
 * and every run its set, so an unnarrowed question has no parameters at all.
 */
export function runListParams(
  agentId: string | undefined,
  query: RunListQuery,
): Record<string, string> {
  const params: Record<string, string> = {};
  if (agentId) {
    params.agent_id = agentId;
    if (query.includeDelegated !== false) params.include_delegations = "true";
  }
  if (query.startedFrom) params.started_from = query.startedFrom;
  if (query.startedTo) params.started_to = query.startedTo;
  if (query.orderBy && query.orderBy !== "started_at") params.order_by = query.orderBy;
  if (query.descending === false) params.descending = "false";
  if (query.rated) params.rated = query.rated;
  if (query.isTest !== undefined) params.test = String(query.isTest);
  if (query.statuses && query.statuses.length > 0) params.status = query.statuses.join(",");
  if (query.partial !== undefined) params.partial = String(query.partial);
  if (query.surface) params.surface = query.surface;
  if (query.source) params.source = query.source;
  if (query.platformWorkKind) params.platform_work_kind = query.platformWorkKind;
  if (query.includeBackground === false) params.include_background = "false";
  if (query.modality) params.modality = query.modality;
  if (query.modelLabel) params.model_label = query.modelLabel;
  if (query.userId) params.user_id = query.userId;
  if (query.groupId) params.group_id = query.groupId;
  if (query.conversationId) params.conversation_id = query.conversationId;
  if (query.triggerId) params.trigger_id = query.triggerId;
  if (query.agentVersionId) params.agent_version_id = query.agentVersionId;
  if (query.skip) params.skip = String(query.skip);
  return params;
}
