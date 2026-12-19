"use client";

import { useDeferredValue, useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { OpenTask } from "@/hooks/use-artifact-actions";

import {
  chooseAppTaskInput,
  createAppTask,
  createAutomaticTask,
  deleteAppTask,
  deleteAppTaskDeliverable,
  getAppTask,
  listAppTasks,
  listProjectTasks,
  redeliverAppTaskRun,
  removeAppTaskInput,
  saveAppTaskState,
  uploadAppTaskInput,
} from "@/lib/app-tasks-api";
import { getProject } from "@/lib/projects-api";
import { qk } from "@/lib/query-keys";
import type { AppTask, AppTaskDestination, ProjectTaskFilters } from "@/types/app-task";

/** How often a task with work in flight is read again: its run moves on without the page. */
const MOVING_POLL_MS = 3000;

function moving(task: AppTask | undefined): boolean {
  if (!task) return false;
  return (
    task.status === "queued" ||
    task.status === "running" ||
    task.runs.some((run) => run.status === "succeeded" && run.delivery === null)
  );
}

/** Tasks a picker shows at once: the most recently active, the rest found by name. */
export const APP_TASKS_SHOWN = 20;

/**
 * The App's tasks the caller may read - their own personal ones, and their Projects' -
 * whose titles contain `search`, most recently active first. `total` counts every
 * match, so a picker can say there are more than it shows.
 */
export function useAppTasks(artifactId: string, search: string, enabled = true) {
  const q = useDeferredValue(search.trim());
  const { data, isLoading, error } = useQuery({
    queryKey: qk.appTasks.ofApp(artifactId, { q, limit: APP_TASKS_SHOWN }),
    queryFn: () => listAppTasks(artifactId, { q, limit: APP_TASKS_SHOWN }),
    enabled,
    placeholderData: (previous) => previous,
  });
  return { tasks: data?.items ?? [], total: data?.total ?? 0, isLoading, error };
}

/** One task in full, read again while its work is in flight. */
export function useAppTask(taskId: string | null) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.appTasks.detail(taskId ?? ""),
    queryFn: () => getAppTask(taskId ?? ""),
    enabled: taskId !== null,
    retry: false,
    refetchInterval: (query) => (moving(query.state.data) ? MOVING_POLL_MS : false),
  });
  return { task: data ?? null, isLoading: taskId !== null && isLoading, error, refetch };
}

/**
 * The task an App's page works in: the one named in the address, if it is this
 * App's and the reader's to read, with its Project's name for the page to show.
 * `missing` says the address names a task that cannot be opened here.
 */
export function useOpenAppTask(artifactId: string, taskId: string | null) {
  const { task, error } = useAppTask(taskId);
  const projectId = task?.project_id ?? null;
  const project = useQuery({
    queryKey: qk.projects.detail(projectId ?? ""),
    queryFn: () => getProject(projectId ?? ""),
    enabled: projectId !== null,
    retry: false,
  });
  const projectName = project.data?.name ?? null;
  const open = useMemo<OpenTask | null>(
    () => (task !== null && task.artifact_id === artifactId ? { task, projectName } : null),
    [task, artifactId, projectName],
  );
  const missing = taskId !== null && (error !== null || (task !== null && open === null));
  return { open, missing };
}

/** A Project's tasks - its Workflow runs, grouped. */
export function useProjectTasks(projectId: string, filters: ProjectTaskFilters) {
  const { data, isLoading, error } = useQuery({
    queryKey: qk.appTasks.ofProject(projectId, filters),
    queryFn: () => listProjectTasks(projectId, filters),
    placeholderData: (previous) => previous,
  });
  return { tasks: data?.items ?? [], total: data?.total ?? 0, isLoading, error };
}

/**
 * The changes a person makes to a task. Each answers with what changed, and the
 * task, its App's list and its Project's list are read again: they all show it.
 */
export function useAppTaskActions() {
  const queryClient = useQueryClient();
  const settled = (task: Pick<AppTask, "id" | "artifact_id" | "project_id"> | null) => {
    const refresh = queryClient.invalidateQueries({ queryKey: qk.appTasks.all() });
    if (task?.project_id) {
      void queryClient.invalidateQueries({ queryKey: qk.projects.files(task.project_id) });
    }
    return refresh;
  };
  const store = (task: AppTask) => {
    queryClient.setQueryData(qk.appTasks.detail(task.id), task);
    void settled(task);
  };

  const automatic = useMutation({ mutationFn: createAutomaticTask, onSuccess: store });
  const create = useMutation({
    mutationFn: (input: { artifactId: string; title: string; destination: AppTaskDestination }) =>
      createAppTask(input.artifactId, input.title, input.destination),
    onSuccess: store,
  });
  const saveState = useMutation({
    mutationFn: (input: {
      taskId: string;
      state: Record<string, unknown>;
      version: number;
      confirmed: boolean;
    }) => saveAppTaskState(input.taskId, input.state, input.version, input.confirmed),
    onSuccess: store,
  });
  const upload = useMutation({
    mutationFn: (input: { task: AppTask; field: string; file: File }) =>
      uploadAppTaskInput(input.task.id, input.field, input.file),
    onSuccess: (_file, input) => settled(input.task),
  });
  const choose = useMutation({
    mutationFn: (input: { task: AppTask; field: string; projectId: string; path: string }) =>
      chooseAppTaskInput(input.task.id, input.field, input.projectId, input.path),
    onSuccess: (_file, input) => settled(input.task),
  });
  const removeInput = useMutation({
    mutationFn: (input: { task: AppTask; fileId: string }) =>
      removeAppTaskInput(input.task.id, input.fileId),
    onSuccess: (_none, input) => settled(input.task),
  });
  const removeDeliverable = useMutation({
    mutationFn: (input: { task: AppTask; fileId: string }) =>
      deleteAppTaskDeliverable(input.task.id, input.fileId),
    onSuccess: (_none, input) => settled(input.task),
  });
  const remove = useMutation({
    mutationFn: (task: AppTask) => deleteAppTask(task.id),
    onSuccess: (_none, task) => {
      queryClient.removeQueries({ queryKey: qk.appTasks.detail(task.id) });
      void settled(task);
    },
  });
  const redeliver = useMutation({
    mutationFn: (input: { taskId: string; runId: string; groupName?: string }) =>
      input.groupName
        ? redeliverAppTaskRun(input.taskId, input.runId, input.groupName)
        : redeliverAppTaskRun(input.taskId, input.runId),
    onSuccess: store,
  });
  return {
    create,
    automatic,
    saveState,
    upload,
    choose,
    removeInput,
    removeDeliverable,
    remove,
    redeliver,
  };
}

/** Read a task again after one of its runs moved. */
export function useRefreshAppTask() {
  const queryClient = useQueryClient();
  return (taskId: string) =>
    void queryClient.invalidateQueries({ queryKey: qk.appTasks.detail(taskId) });
}
