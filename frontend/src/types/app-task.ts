/**
 * App tasks (#3712): one person's work through an App - its saved answers, its
 * input files by revision, its runs and the files they delivered.
 */

import type { PresentedFileOrigin } from "@/lib/presented-file";
import type { WorkflowRunStatus } from "@/lib/workflows/types";

export type AppTaskStatus =
  "draft" | "waiting_for_answers" | "queued" | "running" | "completed" | "failed" | "cancelled";

export const APP_TASK_STATUSES: readonly AppTaskStatus[] = [
  "draft",
  "waiting_for_answers",
  "queued",
  "running",
  "completed",
  "failed",
  "cancelled",
];

/** Where a task keeps its originals and results: a Project folder, or nowhere but itself. */
export type AppTaskDestination =
  { kind: "project"; project_id: string; folder: string } | { kind: "personal" };

/** An input of a task or a file it delivered - never its bytes, never a storage key. */
export interface AppTaskFile {
  id: string;
  role: "input" | "deliverable";
  field: string | null;
  revision: number;
  superseded_in: number | null;
  filename: string;
  content_type: string;
  byte_size: number;
  workflow_run_id: string | null;
  created_at: string;
  created_by_user_id: string | null;
  /** False once an idle task's own copy was cleaned up, or a deliverable was deleted. */
  available: boolean;
  /** Where to open and download it: a Project file, or the task's own. */
  presented: {
    origin: PresentedFileOrigin;
    path: string;
    name: string;
    size: number | null;
  } | null;
}

export interface AppTaskEvent {
  id: string;
  kind: string;
  revision: number;
  actor_user_id: string | null;
  actor_name: string | null;
  workflow_run_id: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface AppTaskRun {
  id: string;
  workflow_id: string;
  workflow_name: string | null;
  status: WorkflowRunStatus;
  revision: number | null;
  started_by_user_id: string | null;
  started_by_name: string | null;
  retry_of_run_id: string | null;
  created_at: string;
  ended_at: string | null;
  error_message: string | null;
  /** How saving the run's results ended; null until it has. */
  delivery: "delivered" | "failed" | null;
  delivery_error: string | null;
}

export interface AppTaskSummary {
  id: string;
  artifact_id: string;
  app_title: string;
  automatic?: boolean;
  pending_group?: string | null;
  project_id: string | null;
  folder: string | null;
  title: string;
  /** The conversation the task's agent runs continue, once one has run (#3898). */
  conversation_id?: string | null;
  status: AppTaskStatus;
  revision: number;
  created_by_user_id: string | null;
  created_by_name: string | null;
  workflow_ids: string[];
  workflow_names: string[];
  run_count: number;
  deliverable_count: number;
  created_at: string;
  last_activity_at: string;
}

export interface AppTask extends AppTaskSummary {
  state: Record<string, unknown>;
  state_version: number;
  scratch_expired_at: string | null;
  /** The reader may save answers, add inputs and submit runs as themselves. */
  can_continue: boolean;
  can_delete: boolean;
  inputs: AppTaskFile[];
  deliverables: AppTaskFile[];
  runs: AppTaskRun[];
  events: AppTaskEvent[];
}

export interface AppTaskList {
  items: AppTaskSummary[];
  total: number;
}

/** A Project's tasks, narrowed as its Workflow runs tab asks. */
export interface ProjectTaskFilters {
  statuses: AppTaskStatus[];
  workflowId: string | null;
  /** ISO dates (`YYYY-MM-DD`), the window's first day and its last. */
  since: string | null;
  until: string | null;
  skip: number;
  limit: number;
}
