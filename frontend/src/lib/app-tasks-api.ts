/**
 * API client for App tasks (#3712): a person's work through an App, read and
 * continued as them. A task's own files are read through the task, which checks
 * its Project (or that the reader created a personal one) on every request.
 */

import { apiClient } from "./api-client";
import type { FileText } from "./file-access";
import type { WorkspaceFiles } from "./sandbox-workspaces-api";
import type {
  AppTask,
  AppTaskDestination,
  AppTaskFile,
  AppTaskList,
  ProjectTaskFilters,
} from "@/types/app-task";

const ROOT = "/app-tasks";

/** An App's tasks, most recently active first: titles containing `q`, at most `limit`. */
export function listAppTasks(
  artifactId: string,
  { q, limit }: { q: string; limit: number },
): Promise<AppTaskList> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (q) query.set("q", q);
  return apiClient.get<AppTaskList>(`/apps/${artifactId}/tasks?${query}`);
}

export function createAutomaticTask(input: {
  artifactId: string;
  requestId: string;
  workflowId: string;
  destination: import("@/types/artifact").ProjectFiling;
}): Promise<AppTask> {
  return apiClient.post<AppTask>(`/apps/${input.artifactId}/tasks`, {
    request_id: input.requestId,
    workflow_id: input.workflowId,
    destination: input.destination,
  });
}

export function createAppTask(
  artifactId: string,
  title: string,
  destination: AppTaskDestination,
): Promise<AppTask> {
  return apiClient.post<AppTask>(`/apps/${artifactId}/tasks`, { title, destination });
}

export function getAppTask(taskId: string): Promise<AppTask> {
  return apiClient.get<AppTask>(`${ROOT}/${taskId}`);
}

export function deleteAppTask(taskId: string): Promise<void> {
  return apiClient.delete<void>(`${ROOT}/${taskId}`);
}

/** Replace the task's saved answers; `version` is the one last read, a newer one is a 409. */
export function saveAppTaskState(
  taskId: string,
  state: Record<string, unknown>,
  version: number,
  confirmed: boolean,
): Promise<AppTask> {
  return apiClient.put<AppTask>(`${ROOT}/${taskId}/state`, { state, version, confirmed });
}

export function uploadAppTaskInput(
  taskId: string,
  field: string,
  file: File,
): Promise<AppTaskFile> {
  const form = new FormData();
  form.append("file", file);
  form.append("field", field);
  return apiClient.upload<AppTaskFile>(`${ROOT}/${taskId}/inputs`, form);
}

export function chooseAppTaskInput(
  taskId: string,
  field: string,
  projectId: string,
  path: string,
): Promise<AppTaskFile> {
  return apiClient.post<AppTaskFile>(`${ROOT}/${taskId}/inputs/from-project`, {
    field,
    project_id: projectId,
    path,
  });
}

export function removeAppTaskInput(taskId: string, fileId: string): Promise<void> {
  return apiClient.delete<void>(`${ROOT}/${taskId}/inputs/${fileId}`);
}

export function deleteAppTaskDeliverable(taskId: string, fileId: string): Promise<void> {
  return apiClient.delete<void>(`${ROOT}/${taskId}/deliverables/${fileId}`);
}

/** Save a run's results again, as the caller, after saving them failed. */
export function redeliverAppTaskRun(
  taskId: string,
  runId: string,
  groupName?: string,
): Promise<AppTask> {
  if (groupName)
    return apiClient.post<AppTask>(`${ROOT}/${taskId}/runs/${runId}/deliver`, {
      group_name: groupName,
    });
  return apiClient.post<AppTask>(`${ROOT}/${taskId}/runs/${runId}/deliver`);
}

/** The files a personal task keeps itself, listed as Files lists a folder. */
export function listAppTaskFiles(taskId: string): Promise<WorkspaceFiles> {
  return apiClient.get<WorkspaceFiles>(`${ROOT}/${taskId}/files`);
}

export async function readAppTaskBytes(
  taskId: string,
  path: string,
  { download = false }: { download?: boolean } = {},
): Promise<Blob> {
  const response = await apiClient.raw(
    `${ROOT}/${taskId}/files/raw?path=${encodeURIComponent(path)}${download ? "&download=true" : ""}`,
  );
  return response.blob();
}

export async function readAppTaskText(taskId: string, path: string): Promise<FileText> {
  return { content: await (await readAppTaskBytes(taskId, path)).text(), truncated: false };
}

/** A Project's tasks - its Workflow runs, grouped - narrowed by status, workflow or date. */
export function listProjectTasks(
  projectId: string,
  filters: ProjectTaskFilters,
): Promise<AppTaskList> {
  const query = new URLSearchParams();
  for (const status of filters.statuses) query.append("status", status);
  if (filters.workflowId !== null) query.set("workflow_id", filters.workflowId);
  if (filters.since !== null) query.set("since", `${filters.since}T00:00:00Z`);
  if (filters.until !== null) {
    // The last day is included: the window ends where the next day starts.
    const next = new Date(`${filters.until}T00:00:00Z`);
    next.setUTCDate(next.getUTCDate() + 1);
    query.set("until", next.toISOString());
  }
  query.set("skip", String(filters.skip));
  query.set("limit", String(filters.limit));
  return apiClient.get<AppTaskList>(`/projects/${projectId}/tasks?${query.toString()}`);
}

/**
 * What a task takes as an input, by suffix - the server's `ALLOWED_SUFFIXES`, which
 * also checks that a PDF or an image is what its name says.
 */
export const APP_TASK_ACCEPT = [
  ".pdf",
  ".doc",
  ".docx",
  ".odt",
  ".rtf",
  ".xls",
  ".xlsx",
  ".ods",
  ".csv",
  ".tsv",
  ".ppt",
  ".pptx",
  ".odp",
  ".txt",
  ".md",
  ".json",
  ".xml",
  ".html",
  ".yaml",
  ".yml",
  ".png",
  ".jpg",
  ".jpeg",
  ".gif",
  ".webp",
  ".zip",
].join(",");
