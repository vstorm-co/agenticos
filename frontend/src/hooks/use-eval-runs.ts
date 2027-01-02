"use client";

import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { livePolling } from "@/lib/live-polling";
import { qk } from "@/lib/query-keys";
import type { Agent, AgentList, AgentSpec } from "@/types/agents";
import type { Dataset, DatasetList } from "@/types/datasets";
import type {
  CaseOutcomeFilter,
  EvalCaseList,
  EvalComparison,
  EvalRun,
  EvalRunEstimate,
  EvalRunList,
  EvalRunRequest,
  EvalRunStatus,
} from "@/types/eval-runs";
import type { Rescored } from "@/types/scoring";

/** How often a run still answering cases is read again. */
export const LIVE_POLL_MS = 3_000;

const LIVE: readonly EvalRunStatus[] = ["queued", "running"];

/** Whether a run is still answering cases, so its numbers can still move. */
export function isLive(status: EvalRunStatus): boolean {
  return LIVE.includes(status);
}

/**
 * One agent's eval runs, newest first, and starting one. `null` while the agent
 * is still to be chosen - a run started from a dataset picks it in the dialog.
 */
export function useEvalRuns(agentId: string | null, { skip = 0, limit = 20 } = {}) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: qk.evalRuns.forAgent(agentId ?? "", { skip, limit }),
    queryFn: () =>
      apiClient.get<EvalRunList>(`/agents/${agentId}/eval-runs?skip=${skip}&limit=${limit}`),
    enabled: agentId !== null,
    ...livePolling(
      LIVE_POLL_MS,
      (runs: EvalRunList | undefined) => runs?.items.some((run) => isLive(run.status)) ?? false,
    ),
  });

  // No `onError` on either: a refusal - over budget, nothing to score - is
  // something the person fixes in the dialog still on screen.
  const estimate = useMutation({
    mutationFn: (request: EvalRunRequest) =>
      apiClient.post<EvalRunEstimate>(`/agents/${agentId}/eval-runs/estimate`, request),
  });
  const start = useMutation({
    mutationFn: (request: EvalRunRequest) =>
      apiClient.post<EvalRun>(`/agents/${agentId}/eval-runs`, request),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: qk.evalRuns.all() }),
  });

  return {
    runs: query.data?.items ?? [],
    total: query.data?.total ?? 0,
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
    estimate,
    start,
  };
}

/** One run, read again while it is live, and stopping it. */
export function useEvalRun(runId: string) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: qk.evalRuns.detail(runId),
    queryFn: () => apiClient.get<EvalRun>(`/eval-runs/${runId}`),
    ...livePolling(
      LIVE_POLL_MS,
      (run: EvalRun | undefined) => run !== undefined && isLive(run.status),
    ),
  });
  const cancel = useMutation({
    mutationFn: () => apiClient.post<EvalRun>(`/eval-runs/${runId}/cancel`, {}),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: qk.evalRuns.all() }),
  });
  return {
    run: query.data,
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
    cancel,
  };
}

export interface CaseQuery {
  arm?: string | null;
  outcome?: CaseOutcomeFilter | null;
  tag?: string | null;
  /** Only these cases - the ones a comparison says broke, say. */
  caseIds?: string[] | null;
  skip?: number;
  limit?: number;
  /** Whether the run is still answering, so the table is read again while it is. */
  live?: boolean;
  enabled?: boolean;
}

/** The read behind a page of a run's cases, for one run or for several at once. */
export function evalCasesQuery(
  runId: string,
  {
    arm = null,
    outcome = null,
    tag = null,
    caseIds = null,
    skip = 0,
    limit = 50,
    live = false,
    enabled = true,
  }: CaseQuery = {},
) {
  return queryOptions({
    queryKey: qk.evalRuns.cases(runId, { arm, outcome, tag, caseIds, skip, limit }),
    queryFn: () => {
      const params = new URLSearchParams({ skip: String(skip), limit: String(limit) });
      if (arm) params.set("arm_id", arm);
      if (outcome) params.set("outcome", outcome);
      if (tag) params.set("tag", tag);
      for (const id of caseIds ?? []) params.append("case_id", id);
      return apiClient.get<EvalCaseList>(`/eval-runs/${runId}/cases?${params}`);
    },
    enabled,
    placeholderData: (previous) => previous,
    ...livePolling<EvalCaseList>(LIVE_POLL_MS, () => live),
  });
}

/** A page of a run's cases, each with every attempt every arm made at it. */
export function useEvalCases(runId: string, asked: CaseQuery = {}) {
  const query = useQuery(evalCasesQuery(runId, asked));
  return {
    cases: query.data?.items ?? [],
    total: query.data?.total ?? 0,
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
  };
}

/**
 * A candidate arm against its baseline - the default one unless another run is
 * named. Read again while the run is live, since its verdict moves with every
 * case answered and nothing else marks it stale when the run finishes.
 */
export function useEvalComparison(
  runId: string,
  {
    arm = null,
    baseline = null,
    live = false,
    enabled = true,
  }: { arm?: string | null; baseline?: string | null; live?: boolean; enabled?: boolean } = {},
) {
  const polling = livePolling<EvalComparison>(LIVE_POLL_MS, () => live);
  const query = useQuery({
    queryKey: qk.evalRuns.comparison(runId, { arm, baseline }),
    enabled,
    queryFn: () => {
      const params = new URLSearchParams();
      if (arm) params.set("arm_id", arm);
      if (baseline) params.set("baseline_run_id", baseline);
      const suffix = params.size ? `?${params}` : "";
      return apiClient.get<EvalComparison>(`/eval-runs/${runId}/comparison${suffix}`);
    },
    retry: (count, error) => (error instanceof ApiError && error.status === 429) || count < 1,
    retryDelay: (_count, error) =>
      error instanceof ApiError && error.status === 429
        ? Math.max(1_000, (error.retryAt ?? Date.now() + 60_000) - Date.now())
        : 1_000,
    meta: polling.meta,
    refetchOnWindowFocus: polling.refetchOnWindowFocus,
    refetchInterval: (current) =>
      current.state.fetchFailureReason instanceof ApiError &&
      current.state.fetchFailureReason.status === 429
        ? false
        : polling.refetchInterval(current),
  });
  return {
    comparison: query.data,
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
  };
}

/** The most score ids one review request takes - the API's own ceiling. */
const REVIEW_BATCH = 500;
/** The most scores the dataset's endpoint grades again in one request. */
const RESCORE_BATCH = 10;
/** The most cases one page of a run's cases holds. */
const CASE_PAGE = 100;

/** As many rows as the agents and datasets listings return in one page. */
const LIST_PAGE = 100;

/**
 * Every agent the caller sees, page by page - the start dialog offers any of
 * them, and the listing's first page alone would hide the rest.
 */
export function useEveryAgent({ enabled = true }: { enabled?: boolean } = {}) {
  const query = useQuery({
    queryKey: qk.agents.every(),
    queryFn: async () => {
      const agents: Agent[] = [];
      for (let skip = 0, total = 1; skip < total; skip += LIST_PAGE) {
        const page = await apiClient.get<AgentList>("/agents", {
          params: { skip: String(skip), limit: String(LIST_PAGE) },
        });
        total = page.total;
        agents.push(...page.items);
      }
      return agents;
    },
    enabled,
  });
  return { agents: query.data ?? [], isLoading: query.isLoading, error: query.error };
}

/**
 * Whether the caller may run any dataset with a case in it - what an eval or a
 * score needs - asked of the server as one row rather than read from every dataset.
 */
export function useRunsADataset({ enabled = true } = {}): boolean {
  const { data } = useQuery({
    queryKey: qk.datasets.runnable(),
    queryFn: () => apiClient.get<DatasetList>("/datasets?runnable=true&limit=1"),
    enabled,
  });
  return (data?.total ?? 0) > 0;
}

/**
 * Every dataset the caller sees, by name and page by page - the start dialog
 * offers any of them, and the listing's first page alone would hide the rest.
 */
export function useEveryDataset() {
  const query = useQuery({
    queryKey: qk.datasets.every(),
    queryFn: async () => {
      const datasets: Dataset[] = [];
      for (let skip = 0, total = 1; skip < total; skip += LIST_PAGE) {
        const page = await apiClient.get<DatasetList>("/datasets", {
          params: { sort: "name", skip: String(skip), limit: String(LIST_PAGE) },
        });
        total = page.total;
        datasets.push(...page.items);
      }
      return datasets;
    },
  });
  return { datasets: query.data ?? [], isLoading: query.isLoading, error: query.error };
}

/**
 * Sending one side's failed answers to the dataset's review queue from the
 * run's page: every failed first answer of `arm`, read page by page, sent in
 * batches. One newer than a case's answer still waiting takes its place.
 */
export function useSendToReview(runId: string, datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (arm: string) => {
      const ids: string[] = [];
      for (let skip = 0, total = 1; skip < total; skip += CASE_PAGE) {
        const page = await apiClient.get<EvalCaseList>(
          `/eval-runs/${runId}/cases?outcome=failed&arm_id=${arm}&skip=${skip}&limit=${CASE_PAGE}`,
        );
        total = page.total;
        for (const item of page.items) {
          const first = item.attempts.find((a) => a.arm_id === arm && a.attempt === 0);
          if (first?.score) ids.push(first.score.id);
        }
      }
      let queued = 0;
      let replaced = 0;
      let already = 0;
      for (let at = 0; at < ids.length; at += REVIEW_BATCH) {
        const sent = await apiClient.post<{ queued: number; replaced: number; already: number }>(
          `/datasets/${datasetId}/scores/review`,
          { score_ids: ids.slice(at, at + REVIEW_BATCH) },
        );
        queued += sent.queued;
        replaced += sent.replaced;
        already += sent.already;
      }
      return { queued, replaced, already };
    },
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: qk.datasets.allScores(datasetId) }),
        queryClient.invalidateQueries({ queryKey: qk.datasets.allReviewQueue() }),
        // The run counts what is left to send; read it again, or the same go twice.
        queryClient.invalidateQueries({ queryKey: qk.evalRuns.detail(runId) }),
      ]),
  });
}

/**
 * Grades again the run's answers a scorer reached no verdict on - the judge
 * errored or was skipped. The agent is not run again; the dataset's endpoint
 * takes ten scores a request, so they go in batches, and the runs' verdicts and
 * the dataset's scores are read afresh whatever the outcome.
 */
export function useRescoreRun(datasetId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (scoreIds: string[]) => {
      let rescored = 0;
      for (let at = 0; at < scoreIds.length; at += RESCORE_BATCH) {
        const batch = await apiClient.post<Rescored>(`/datasets/${datasetId}/scores/rescore`, {
          score_ids: scoreIds.slice(at, at + RESCORE_BATCH),
        });
        rescored += batch.rescored.length;
      }
      return rescored;
    },
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: qk.evalRuns.all() }),
        queryClient.invalidateQueries({ queryKey: qk.datasets.allScores(datasetId) }),
      ]),
  });
}

/** The spec one side of a run answered with - what History compares a version with. */
export function useEvalArmSpec(runId: string | null, armId: string | null) {
  const query = useQuery({
    queryKey: qk.evalRuns.armSpec(runId ?? "", armId ?? ""),
    queryFn: () => apiClient.get<AgentSpec>(`/eval-runs/${runId}/arms/${armId}/spec`),
    enabled: runId !== null && armId !== null,
    staleTime: Infinity,
  });
  return { spec: query.data, isLoading: query.isLoading, error: query.error };
}

/** A dataset's runs over the agents the caller may see, newest first. */
export function useDatasetEvalRuns(
  datasetId: string,
  { skip = 0, limit = 100, enabled = true } = {},
) {
  const query = useQuery({
    queryKey: qk.evalRuns.forDataset(datasetId, { skip, limit }),
    queryFn: () =>
      apiClient.get<EvalRunList>(`/datasets/${datasetId}/eval-runs?skip=${skip}&limit=${limit}`),
    enabled,
    ...livePolling(
      LIVE_POLL_MS,
      (runs: EvalRunList | undefined) => runs?.items.some((run) => isLive(run.status)) ?? false,
    ),
  });
  return {
    runs: query.data?.items ?? [],
    total: query.data?.total ?? 0,
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
  };
}

/**
 * The agent's runs of its draft, newest first: of the draft as it stands now
 * (`current`), or of another draft since the latest version was published
 * (`earlier`) - the test the draft has moved away from. A check of suggestions
 * since accepted counts as a test of the draft it made. The latest alone unless
 * `limit` asks for more.
 */
export function useDraftEvalRuns(
  agentId: string | null,
  {
    enabled = true,
    draft = "current",
    limit = 1,
  }: { enabled?: boolean; draft?: "current" | "earlier"; limit?: number } = {},
) {
  const query = useQuery({
    queryKey: qk.evalRuns.forDraft(agentId ?? "", draft, limit),
    queryFn: () =>
      apiClient.get<EvalRunList>(`/agents/${agentId}/eval-runs?draft=${draft}&limit=${limit}`),
    enabled: enabled && agentId !== null,
  });
  return {
    runs: query.data?.items ?? [],
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
  };
}

/** The organization's latest runs the caller may read, a page at a time - the dashboard's card and /evals. */
export function useRecentEvalRuns(limit = 5, { skip = 0, enabled = true } = {}) {
  const query = useQuery({
    queryKey: qk.evalRuns.recent(limit, skip),
    queryFn: () => apiClient.get<EvalRunList>(`/eval-runs/recent?skip=${skip}&limit=${limit}`),
    enabled,
    ...livePolling(
      LIVE_POLL_MS,
      (runs: EvalRunList | undefined) => runs?.items.some((run) => isLive(run.status)) ?? false,
    ),
  });
  return {
    runs: query.data?.items ?? [],
    total: query.data?.total ?? 0,
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
  };
}
