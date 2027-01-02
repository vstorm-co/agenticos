import type { Visibility } from "./sharing";

/**
 * A project: instructions and files in one container, shared by every chat in it.
 *
 * Its chats, files and instructions are everybody's the project is shared with:
 * `chat_count` counts every chat in it, whoever started it.
 */
export interface ProjectWorkspaceMove {
  job_id: string;
  status: "queued" | "running" | "succeeded" | "dead" | "cancelled";
  target_name: string;
  copied_files: number;
  total_files: number;
  copied_bytes: number;
}

export interface Project {
  workspace_move?: ProjectWorkspaceMove | null;
  id: string;
  name: string;
  description: string | null;
  instructions: string;
  default_agent_id: string | null;
  /** Null when the caller may not see the default agent, or there is none. */
  default_agent_name: string | null;
  owner_user_id: string | null;
  visibility: Visibility;
  /** `service` - a container with a shell - or `state`, files the platform stores. */
  backend: "service" | "state";
  runtime: string | null;
  sandbox_connection_id?: string | null;
  sandbox_connection_name?: string | null;
  chat_count: number;
  has_unread_chats?: boolean;
  last_active_at: string | null;
  /** Tasks on its board, cancelled ones aside; absent from an older server. */
  task_count?: number;
  tasks_done?: number;
  /** Of `task_count`, those that wait for a person or are blocked. */
  tasks_waiting?: number;
  shared_groups: string[];
  /** May chat in it and add files. */
  can_use: boolean;
  /** Detail only. Includes a grant on the existing board. */
  can_edit_task_board?: boolean | null;
  /** May change, share or delete it. */
  can_edit: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface ProjectList {
  items: Project[];
  total: number;
}

export interface ProjectCreate {
  backend?: "auto" | "service" | "state";
  sandbox_connection_id?: string | null;
  name: string;
  description?: string | null;
  instructions?: string;
  default_agent_id?: string | null;
  visibility?: Visibility;
  group_ids?: string[];
  user_ids?: string[];
}

export type ProjectUpdate = Partial<
  Pick<Project, "name" | "description" | "instructions" | "default_agent_id">
>;

export type ProjectExecutionStatus =
  | "ready"
  | "transport_unchecked"
  | "files_only"
  | "private_workspace_required"
  | "docker_required"
  | "mounts_disabled"
  | "connection_unavailable"
  | "gateway_unavailable"
  | "new_conversation_required";

export interface ProjectExecutionReadiness {
  status: ProjectExecutionStatus;
  result_directory: "PROJECT_DIR";
}
