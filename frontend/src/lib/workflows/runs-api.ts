/**
 * API client for a workflow's runs - `backend/app/api/routes/v1/workflow_runs.py`.
 *
 * Thin wrappers over `apiClient`, one per route; `use-workflow-runs.ts` calls
 * these, components never do.
 */

import { apiClient } from "@/lib/api-client";
import { saveBlob } from "@/lib/file-access";
import type {
  RunHistoryQuery,
  ReplyExpectation,
  ReplyExpectationEdit,
  StepChoice,
  WaitingWorkflowQuestion,
  WorkflowGraph,
  WorkflowNodeRunList,
  WorkflowRunFile,
  WorkflowRunFileList,
  WorkflowRunList,
  WorkflowRunRead,
  WorkflowQuestionRead,
  WorkflowQuestionResponses,
  WorkflowRunStart,
} from "@/lib/workflows/types";

const ROOT = "/workflow-runs";

/** The latest runs of one workflow, newest first. */
export async function listWorkflowRuns(workflowId: string): Promise<WorkflowRunList> {
  return apiClient.get<WorkflowRunList>(ROOT, {
    params: { workflow_id: workflowId, limit: "100" },
  });
}

/** Runs a history page shows at once. */
export const RUN_HISTORY_PAGE = 25;

/** One page of a run history, newest first, filtered on the server. */
export async function listRunHistory(query: RunHistoryQuery): Promise<WorkflowRunList> {
  const params: Record<string, string> = {
    skip: String(query.page * RUN_HISTORY_PAGE),
    limit: String(RUN_HISTORY_PAGE),
  };
  if (query.workflowId !== undefined) params["workflow_id"] = query.workflowId;
  const { status } = query;
  if (typeof status === "string") params["status"] = status;
  if (query.mode !== undefined) params["mode"] = query.mode;
  if (query.stepTest !== undefined) params["step_test"] = String(query.stepTest);
  if (query.triggeredBy !== undefined) params["triggered_by"] = query.triggeredBy;
  if (query.createdAfter !== undefined) params["created_after"] = query.createdAfter;
  return apiClient.get<WorkflowRunList>(ROOT, {
    params:
      status === undefined || typeof status === "string"
        ? params
        : [
            ...Object.entries(params),
            ...status.map((value): [string, string] => ["status", value]),
          ],
  });
}

/** Run again what a run ran, from where it stopped. */
export async function retryWorkflowRun(runId: string): Promise<WorkflowRunRead> {
  return apiClient.post<WorkflowRunRead>(`${ROOT}/${runId}/retry`);
}

/** Decide what becomes of a step that needs attention, on the run it is in. */
export async function resolveWorkflowRunStep(
  runId: string,
  nodeRunId: string,
  choice: StepChoice,
): Promise<WorkflowRunRead> {
  return apiClient.post<WorkflowRunRead>(`${ROOT}/${runId}/steps/${nodeRunId}/rerun`, { choice });
}

/** Ask the agent a step is running to stop. The step settles once its worker lets go. */
export async function stopStepAgent(runId: string, nodeRunId: string): Promise<WorkflowRunRead> {
  return apiClient.post<WorkflowRunRead>(`${ROOT}/${runId}/steps/${nodeRunId}/stop`);
}

export async function getWorkflowRun(runId: string): Promise<WorkflowRunRead> {
  return apiClient.get<WorkflowRunRead>(`${ROOT}/${runId}`);
}

/** The most steps the route answers in one page (`limit: le=500`). */
const NODE_RUNS_PAGE = 500;

/**
 * Every step the run took, loop iterations included - every page of them.
 *
 * A loop can take a run to thousands of steps, and the run page counts, draws and
 * lists what this returns, so one page would hide every later iteration and its
 * failures.
 */
export async function listWorkflowRunNodes(runId: string): Promise<WorkflowNodeRunList> {
  const page = (skip: number) =>
    apiClient.get<WorkflowNodeRunList>(`${ROOT}/${runId}/nodes`, {
      params: { skip: String(skip), limit: String(NODE_RUNS_PAGE) },
    });
  const first = await page(0);
  const items = [...first.items];
  while (items.length < first.total) {
    const next = await page(items.length);
    // The run shrank between pages - nothing is left to read.
    if (next.items.length === 0) break;
    items.push(...next.items);
  }
  return { items, total: first.total };
}

/** The graph the run executes: its version's, or a test run's draft snapshot. */
export async function getWorkflowRunGraph(runId: string): Promise<WorkflowGraph> {
  const { graph } = await apiClient.get<{ graph: WorkflowGraph }>(`${ROOT}/${runId}/graph`);
  return graph;
}

/** A run to start, with the files chosen for its file fields, by field name. */
export type WorkflowRunStartWithFiles = WorkflowRunStart & {
  files?: Readonly<Record<string, readonly File[]>>;
};

/**
 * Start a run. Files chosen for its file fields go with it in one multipart request,
 * and each becomes one of the run's own files.
 */
export async function startWorkflowRun({
  files = {},
  ...start
}: WorkflowRunStartWithFiles): Promise<WorkflowRunRead> {
  const chosen = Object.entries(files).flatMap(([field, list]) =>
    list.map((file) => [field, file] as const),
  );
  if (chosen.length === 0) return apiClient.post<WorkflowRunRead>(ROOT, start);
  const form = new FormData();
  form.append("start", JSON.stringify(start));
  for (const [field, file] of chosen) {
    form.append("fields", field);
    form.append("files", file);
  }
  return apiClient.post<WorkflowRunRead>(`${ROOT}/with-files`, form);
}

export async function cancelWorkflowRun(runId: string): Promise<WorkflowRunRead> {
  return apiClient.post<WorkflowRunRead>(`${ROOT}/${runId}/cancel`);
}

/** The files the run's steps stored, oldest first. */
export async function listWorkflowRunFiles(runId: string): Promise<WorkflowRunFileList> {
  return apiClient.get<WorkflowRunFileList>(`${ROOT}/${runId}/files`);
}

/**
 * Save one of the run's files to disk.
 *
 * Fetched with `raw` and saved from a blob rather than followed as a link: the
 * route is organization-scoped, and a bare link would arrive without the header
 * and be answered for the caller's personal organization.
 */
export async function downloadWorkflowRunFile(runId: string, file: WorkflowRunFile): Promise<void> {
  const response = await apiClient.raw(`${ROOT}/${runId}/files/${file.id}`);
  saveBlob(await response.blob(), file.filename ?? file.id);
}

/** Correct or pause an expectation; the account cannot be silently replaced. */
export async function editReplyExpectation(
  runId: string,
  nodeRunId: string,
  body: ReplyExpectationEdit,
): Promise<ReplyExpectation> {
  return apiClient.put<ReplyExpectation>(
    `${ROOT}/${runId}/steps/${nodeRunId}/reply-expectation`,
    body,
  );
}

/** Workflow steps that the signed-in reader can answer from their Inbox. */
export interface WaitingWorkflowQuestions {
  items: WaitingWorkflowQuestion[];
  total: number;
}

export function listWaitingWorkflowQuestions(skip: number, signal: AbortSignal) {
  return apiClient.get<WaitingWorkflowQuestions>(`${ROOT}/waiting-questions`, {
    params: { skip: String(skip) },
    signal,
  });
}

/** Pending questions visible to the signed-in person who started the agent step. */
export async function listWorkflowRunQuestions(runId: string): Promise<WorkflowQuestionRead[]> {
  return apiClient.get<WorkflowQuestionRead[]>(`${ROOT}/${runId}/questions`);
}

/** Save answers for the suspended step and queue its existing agent conversation. */
export async function answerWorkflowRunQuestions(
  runId: string,
  nodeRunId: string,
  responses: WorkflowQuestionResponses,
): Promise<WorkflowRunRead> {
  return apiClient.post<WorkflowRunRead>(`${ROOT}/${runId}/nodes/${nodeRunId}/answers`, {
    responses,
  });
}
