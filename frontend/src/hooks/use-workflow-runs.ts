"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { ApiError, fieldProblems, getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { listRunLogs } from "@/lib/workflows/logs-api";
import {
  cancelWorkflowRun,
  editReplyExpectation,
  getWorkflowRun,
  getWorkflowRunGraph,
  listWorkflowRunFiles,
  listWorkflowRunNodes,
  listRunHistory,
  listWorkflowRuns,
  resolveWorkflowRunStep,
  retryWorkflowRun,
  startWorkflowRun,
  stopStepAgent,
} from "@/lib/workflows/runs-api";
import {
  isRunTerminal,
  type RunHistoryQuery,
  type ReplyExpectationEdit,
  type StepChoice,
  type WorkflowGraph,
  type WorkflowNodeRunRead,
  type WorkflowRunRead,
} from "@/lib/workflows/types";
import { ranIn } from "@/lib/workflows/step-data";
import { toastDone } from "@/lib/toast";
import { refusalText } from "@/lib/workflows/refusal-text";
import { isTableRefusalField } from "@/lib/workflows/table-drift";
import { nodeCopyKey } from "@/lib/workflows/node-copy";
import { useWorkflowEditorStore } from "@/stores/workflow-editor-store";

/** How often a live run is read again - its steps move on their own. */
const LIVE_POLL_MS = 2000;

/** A workflow's runs and admission; a visible input form owns field refusals. */
export function useWorkflowRuns(
  workflowId: string,
  inputErrorsInForm = false,
  options: { startFeedback?: "toast" | "inline" } = {},
) {
  const t = useTranslations("pages.workflows");
  const tErrors = useTranslations("errors");
  const tNodes = useTranslations("workflowNodes");
  const queryClient = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: qk.workflows.runs(workflowId),
    queryFn: () => listWorkflowRuns(workflowId),
    // Poll while anything on the page is still moving, and stop once all is still.
    refetchInterval: (query) =>
      query.state.data?.items.some((run) => !isRunTerminal(run.status)) ? LIVE_POLL_MS : false,
  });
  const start = useMutation({
    mutationFn: startWorkflowRun,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: qk.workflows.runs(workflowId) });
      if (options.startFeedback !== "inline") toastDone(t("runStarted"));
    },
    onError: (error) => {
      const all = fieldProblems(error);
      // Refresh stale references, while retaining refusals a refresh cannot settle:
      // a missing table, lost access or an invalid column needs the author's edit.
      const graph = useWorkflowEditorStore.getState().graph;
      const isTable = (field: string) => isTableRefusalField(field, graph);
      const tables = all.some(({ field }) => isTable(field));
      if (tables) {
        useWorkflowEditorStore.getState().refreshTables();
      }
      const toastFields = inputErrorsInForm
        ? all.filter(({ field }) => field !== "input" && !field.startsWith("input."))
        : all;
      if (toastFields.length > 0)
        toast.error(
          toastFields
            .map((problem) =>
              refusalText(
                problem,
                graph ??
                  queryClient.getQueryData<{ draft_graph?: WorkflowGraph | null }>(
                    qk.workflows.detail(workflowId),
                  )?.draft_graph,
                (definitionId) => {
                  const key = `node.${nodeCopyKey(definitionId)}.name`;
                  return tNodes.has(key) ? tNodes(key) : definitionId;
                },
              ),
            )
            .join("\n"),
        );
      else if (all.length === 0) toast.error(getErrorMessage(error, tErrors));
    },
  });
  return { runs: data?.items ?? [], total: data?.total ?? 0, isLoading, start };
}

/** A filtered page of runs, one workflow's or every workflow's, read again while any is live. */
export function useRunHistory(query: RunHistoryQuery, { pollWhenEmpty = false } = {}) {
  const { data, isLoading, isPlaceholderData, error, refetch } = useQuery({
    queryKey: qk.workflows.runHistory(query),
    queryFn: () => listRunHistory(query),
    placeholderData: (previous) => previous,
    refetchInterval: (current) =>
      pollWhenEmpty || current.state.data?.items.some((run) => !isRunTerminal(run.status))
        ? LIVE_POLL_MS
        : false,
  });
  return {
    runs: data?.items ?? [],
    total: data?.total ?? 0,
    isLoading,
    isPlaceholderData,
    error,
    refetch,
  };
}

/**
 * The run that started this one - the caller of a workflow it ran, the run whose
 * failure it answers - for a link back to it. `refused` when the caller may not
 * open that run: its workflow is not shared with them.
 */
export function useCausingRun(runId: string | null) {
  const { data, isError } = useQuery({
    queryKey: qk.workflows.run(runId ?? ""),
    queryFn: () => getWorkflowRun(runId as string),
    enabled: runId !== null,
    // A 404 is an answer, not a blip.
    retry: false,
  });
  return { causing: data ?? null, refused: isError };
}

/** Cancel by ID from any run surface without subscribing to its detail. */
export function useCancelWorkflowRun(runId: string) {
  const t = useTranslations("pages.workflows");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => cancelWorkflowRun(runId),
    onSuccess: async (cancelled) => {
      const runKey = qk.workflows.run(runId);
      // A detail read started before cancellation can still return a live status.
      await queryClient.cancelQueries({ queryKey: runKey, exact: true });
      queryClient.setQueryData(runKey, cancelled);
      void queryClient.invalidateQueries({ queryKey: qk.workflows.runNodes(runId) });
      void queryClient.invalidateQueries({ queryKey: qk.workflows.waitingQuestions() });
      toast.success(t("runCancelled"), {
        description: t("runExternalWorkMayContinue"),
        position: "bottom-center",
        duration: 6000,
      });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: qk.workflows.runs(cancelled.workflow_id) }),
        queryClient.invalidateQueries({ queryKey: qk.workflows.allRuns() }),
      ]);
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });
}

/** Stop the agent one step is running; the run itself goes on. */
export function useStopStepAgent(runId: string, nodeRunId: string) {
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => stopStepAgent(runId, nodeRunId),
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
    // A refusal means the step settled first, so what it is now is read either way.
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: qk.workflows.run(runId) }),
        queryClient.invalidateQueries({ queryKey: qk.workflows.runNodes(runId) }),
      ]),
  });
}

/** Whether an ended run still has a step that will settle: cut short with it, or stopped. */
function stillSettling(run: WorkflowRunRead | undefined, nodes: WorkflowNodeRunRead[] | undefined) {
  return (
    run !== undefined &&
    isRunTerminal(run.status) &&
    (nodes?.some(
      (node) =>
        node.last_attempt_status === "in_flight" &&
        (run.status === "cancelled" || node.stop_requested === true),
    ) ??
      false)
  );
}

/** One run - its state, its steps and its graph, read again while it is live. */
export function useWorkflowRun(runId: string) {
  const t = useTranslations("pages.workflows");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const live = (run: WorkflowRunRead | undefined) =>
    run !== undefined && !isRunTerminal(run.status);
  const run = useQuery({
    enabled: runId !== "",
    queryKey: qk.workflows.run(runId),
    queryFn: () => getWorkflowRun(runId),
    refetchInterval: (query) => (live(query.state.data) ? LIVE_POLL_MS : false),
  });
  // The steps, files and logs of a run settle with its end, so an answer is final
  // only if it was asked for once the run was known to have ended. When it arrived
  // proves nothing: one read before the end can still answer after it.
  // Each read below therefore takes `final` first, before it asks.
  const endKnown = () => {
    const known = queryClient.getQueryData<WorkflowRunRead>(qk.workflows.run(runId));
    return known !== undefined && isRunTerminal(known.status);
  };
  const nodes = useQuery({
    enabled: runId !== "",
    queryKey: qk.workflows.runNodes(runId),
    queryFn: async () => ({ final: endKnown(), ...(await listWorkflowRunNodes(runId)) }),
    refetchInterval: (query) =>
      live(run.data) || stillSettling(run.data, query.state.data?.items) ? LIVE_POLL_MS : false,
  });
  const files = useQuery({
    enabled: runId !== "",
    queryKey: qk.workflows.runFiles(runId),
    queryFn: async () => ({ final: endKnown(), ...(await listWorkflowRunFiles(runId)) }),
    refetchInterval: live(run.data) ? LIVE_POLL_MS : false,
  });
  // The lines the steps' quick logs wrote: one per settled step, so a live run's
  // are read with its steps.
  const logs = useQuery({
    enabled: runId !== "",
    queryKey: qk.workflows.runLogs(runId),
    queryFn: async () => ({ final: endKnown(), ...(await listRunLogs(runId)) }),
    refetchInterval: live(run.data) ? LIVE_POLL_MS : false,
  });
  // Whatever an ended run's page holds that is not final is read once more, and that
  // read is: a run seen live here, one that ended while the page loaded, and one
  // opened long after its end, whose first reads all go out together.
  const ended = run.data !== undefined && isRunTerminal(run.data.status);
  const nodesBehind = ended && nodes.data !== undefined && !nodes.data.final;
  const filesBehind = ended && files.data !== undefined && !files.data.final;
  const logsBehind = ended && logs.data !== undefined && !logs.data.final;
  useEffect(() => {
    if (nodesBehind) void queryClient.invalidateQueries({ queryKey: qk.workflows.runNodes(runId) });
  }, [nodesBehind, queryClient, runId]);
  useEffect(() => {
    if (filesBehind) void queryClient.invalidateQueries({ queryKey: qk.workflows.runFiles(runId) });
  }, [filesBehind, queryClient, runId]);
  useEffect(() => {
    if (logsBehind) void queryClient.invalidateQueries({ queryKey: qk.workflows.runLogs(runId) });
  }, [logsBehind, queryClient, runId]);
  // A cancelled run's step still in flight, or a stopped one, can settle after the run ended, booking
  // a late cost and writing its log line: once the last such attempt settles, the
  // run and its logs are read once more, so the page shows the final total.
  const draining = stillSettling(run.data, nodes.data?.items);
  const [drainingRun, setDrainingRun] = useState<string | null>(null);
  const [drained, setDrained] = useState<{ runId: string; at: number } | null>(null);
  if (draining && drainingRun !== runId) setDrainingRun(runId);
  if (!draining && drainingRun !== null && nodes.data !== undefined) {
    setDrainingRun(null);
    if (drainingRun === runId) setDrained({ runId, at: nodes.dataUpdatedAt });
  }
  useEffect(() => {
    if (drained === null || drained.runId !== runId) return;
    void queryClient.invalidateQueries({ queryKey: qk.workflows.run(runId), exact: true });
    void queryClient.invalidateQueries({ queryKey: qk.workflows.runLogs(runId) });
  }, [drained, queryClient, runId]);
  const graph = useQuery({
    enabled: runId !== "",
    queryKey: qk.workflows.runGraph(runId),
    queryFn: () => getWorkflowRunGraph(runId),
    staleTime: Infinity,
  });
  const cancel = useCancelWorkflowRun(runId);
  const retry = useMutation({
    mutationFn: () => retryWorkflowRun(runId),
    onSuccess: (started) => {
      void queryClient.invalidateQueries({ queryKey: qk.workflows.runs(started.workflow_id) });
      toastDone(t("runRetried"));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });
  // One step decided in place: the run answers as it now stands, and its steps are read again.
  const resolveStep = useMutation({
    mutationFn: ({ nodeRunId, choice }: { nodeRunId: string; choice: StepChoice }) =>
      resolveWorkflowRunStep(runId, nodeRunId, choice),
    onSuccess: (resolved) => {
      queryClient.setQueryData(qk.workflows.run(runId), resolved);
      void queryClient.invalidateQueries({ queryKey: qk.workflows.runNodes(runId) });
      toastDone(t("stepResolved"));
    },
    onError: (error) => {
      toast.error(getErrorMessage(error, tErrors));
      // A conflict means the run moved on - someone resolved the step, or it ended: read
      // what it is now, so the page stops offering a choice that no longer exists.
      if (error instanceof ApiError && error.status === 409) {
        void queryClient.invalidateQueries({ queryKey: qk.workflows.run(runId) });
        void queryClient.invalidateQueries({ queryKey: qk.workflows.runNodes(runId) });
      }
    },
  });
  return {
    run: run.data ?? null,
    isLoading: run.isLoading,
    error: run.error ?? nodes.error ?? files.error ?? graph.error,
    /** The run's own read alone: refused steps or files do not make the run unavailable. */
    runError: run.error,
    refetch: () => Promise.all([run.refetch(), nodes.refetch(), files.refetch(), graph.refetch()]),
    nodes: nodes.data?.items ?? [],
    files: files.data?.items ?? [],
    logs: logs.data?.items ?? [],
    logsError: logs.error,
    graph: graph.data ?? null,
    cancel,
    retry,
    resolveStep,
  };
}

/** Private expectation controls use the same run and step cache as the run page. */
export function useEditReplyExpectation(runId: string, nodeRunId: string) {
  const client = useQueryClient();
  const tErrors = useTranslations("errors");
  return useMutation({
    mutationFn: (body: ReplyExpectationEdit) => editReplyExpectation(runId, nodeRunId, body),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: qk.workflows.runNodes(runId) });
    },
    onError: (error) => {
      toast.error(getErrorMessage(error, tErrors));
      void client.invalidateQueries({ queryKey: qk.workflows.runNodes(runId) });
    },
  });
}

/** Where a reused step really ran: the run, and how long it took there. */
export interface ReusedOrigin {
  runId: string;
  durationMs: number | null;
}

/** An earlier run no longer changes, so what was read of it is kept this long. */
const ORIGIN_STALE_MS = 60_000;

/** How many retries back a step's real run is looked for. */
const MAX_CHAIN = 25;

/**
 * For a retry run, the run that really ran each reused step. It follows
 * `retry_of_run_id` back through the earlier runs' steps until the step there
 * was not reused: one read of the steps per run on the way, and one of the run
 * itself to find the next. Reads go through the query cache, and nothing is
 * read for a run that is not a retry or has no reused step. A step whose real
 * run cannot be found has no entry.
 */
export function useReusedOrigins(
  retryOfRunId: string | null,
  reusedNodeIds: string[],
): Map<string, ReusedOrigin> {
  const queryClient = useQueryClient();
  const wanted = [...reusedNodeIds].sort();
  const { data } = useQuery({
    queryKey: ["workflows", "reusedOrigins", retryOfRunId, wanted],
    enabled: retryOfRunId !== null && wanted.length > 0,
    queryFn: async () => {
      const found = new Map<string, ReusedOrigin>();
      const open = new Set(wanted);
      let current = retryOfRunId;
      for (let depth = 0; current !== null && open.size > 0 && depth < MAX_CHAIN; depth += 1) {
        const runId: string = current;
        const rows = await queryClient.fetchQuery({
          queryKey: qk.workflows.runNodes(runId),
          queryFn: () => listWorkflowRunNodes(runId),
          staleTime: ORIGIN_STALE_MS,
        });
        for (const nodeId of [...open]) {
          const ran = ranIn(rows.items, nodeId);
          if (ran === null) continue;
          found.set(nodeId, { runId, durationMs: ran.durationMs });
          open.delete(nodeId);
        }
        if (open.size === 0) break;
        const earlier = await queryClient.fetchQuery({
          queryKey: qk.workflows.run(runId),
          queryFn: () => getWorkflowRun(runId),
          staleTime: ORIGIN_STALE_MS,
        });
        current = earlier.retry_of_run_id;
      }
      return found;
    },
  });
  return useMemo(() => data ?? new Map<string, ReusedOrigin>(), [data]);
}
