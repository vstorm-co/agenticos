/**
 * An existing file an agent or an App shows as a card (#3686, #3712).
 *
 * The card names the file where it is kept - a project, one agent workspace, or a
 * personal App task -
 * and its path there; it is not a copy and grants nothing. Every read goes through
 * that origin's own routes, which check the reader's access each time, so the
 * card and Files open the same stored file under the same rules, and a revoked
 * grant or a deleted file is refused the way Files refuses it.
 */

import { listAppTaskFiles, readAppTaskBytes, readAppTaskText } from "./app-tasks-api";
import { saveBlob, type FileAccess } from "./file-access";
import { prepareHtmlFilePreview } from "./html-file-preview";
import { listProjectFiles } from "./projects-api";
import { qk } from "./query-keys";
import {
  readWorkspaceFiles,
  type WorkspaceFile,
  type WorkspaceFiles,
} from "./sandbox-workspaces-api";
import { workspaceFileAccess } from "./workspace-files";

export type PresentedFileOrigin =
  | { readonly kind: "agent"; readonly workspace_id: string }
  | { readonly kind: "project"; readonly project_id: string }
  /** A personal App task's own files, at `<file id>/<name>` (#3712). */
  | { readonly kind: "task"; readonly task_id: string };

export interface PresentedFile {
  readonly origin: PresentedFileOrigin;
  readonly path: string;
  readonly name: string;
  readonly size: number | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function origin(value: unknown): PresentedFileOrigin | null {
  if (!isRecord(value)) return null;
  if (value.kind === "agent" && typeof value.workspace_id === "string") {
    return { kind: "agent", workspace_id: value.workspace_id };
  }
  if (value.kind === "project" && typeof value.project_id === "string") {
    return { kind: "project", project_id: value.project_id };
  }
  if (value.kind === "task" && typeof value.task_id === "string") {
    return { kind: "task", task_id: value.task_id };
  }
  return null;
}

/** One file reference, as the server serialised it; null for anything else. */
export function asPresentedFile(value: unknown): PresentedFile | null {
  if (!isRecord(value)) return null;
  const where = origin(value.origin);
  if (where === null || typeof value.path !== "string" || value.path === "") return null;
  const name =
    typeof value.name === "string" && value.name !== ""
      ? value.name
      : (value.path.split("/").filter(Boolean).pop() ?? value.path);
  return {
    origin: where,
    path: value.path,
    name,
    size: typeof value.size === "number" ? value.size : null,
  };
}

/** What `present_file` answered, or null when it refused (its answer is then a sentence). */
export function parsePresentedFile(result: string): PresentedFile | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(result);
  } catch {
    return null;
  }
  return isRecord(parsed) ? asPresentedFile(parsed.presented_file) : null;
}

/** How the card reads the file: through its origin's own routes, as Files does. */
export function presentedFileAccess(file: PresentedFile, path: string): FileAccess {
  const where = file.origin;
  if (where.kind === "task") return appTaskFileAccess(where.task_id, path);
  return workspaceFileAccess(
    where.kind === "project"
      ? { kind: "project", id: where.project_id }
      : { kind: "workspace", id: where.workspace_id },
    path,
  );
}

/** The origin's own listing: the same request, and cache entry, Files reads it with. */
export function presentedFileListing(file: PresentedFile): {
  queryKey: readonly unknown[];
  queryFn: () => Promise<WorkspaceFiles>;
} {
  const where = file.origin;
  if (where.kind === "project") {
    return {
      queryKey: qk.projects.files(where.project_id),
      queryFn: () => listProjectFiles(where.project_id),
    };
  }
  if (where.kind === "task") {
    return {
      queryKey: qk.appTasks.files(where.task_id),
      queryFn: () => listAppTaskFiles(where.task_id),
    };
  }
  return {
    queryKey: qk.sandboxWorkspaces.files(where.workspace_id),
    queryFn: () => readWorkspaceFiles(where.workspace_id),
  };
}

/** One file a personal App task keeps, as the shared viewer takes it. */
function appTaskFileAccess(taskId: string, path: string): FileAccess {
  return {
    textKey: qk.appTasks.file(taskId, path),
    bytesKey: qk.appTasks.bytes(taskId, path),
    readText: () => readAppTaskText(taskId, path),
    readPreview: async () =>
      prepareHtmlFilePreview(
        path,
        await readAppTaskText(taskId, path),
        // `<file id>/style.css` names the file the same run delivered as `style.css`:
        // the task resolves it beside this one, and refuses any other name.
        (asset) => readAppTaskText(taskId, asset),
        (asset) => readAppTaskBytes(taskId, asset),
      ),
    readBytes: () => readAppTaskBytes(taskId, path),
    download: async () => {
      const blob = await readAppTaskBytes(taskId, path, { download: true });
      saveBlob(blob, path.split("/").filter(Boolean).pop() ?? "file");
    },
  };
}

function bare(path: string): string {
  return path.replace(/^\.\//, "").replace(/^\/+/, "");
}

/**
 * The listing's entry for this file. Project and task paths are relative to
 * their own roots. A sandbox listing may also include its /workspace mount.
 */
export function listedEntry(
  items: readonly WorkspaceFile[],
  path: string,
  kind: PresentedFileOrigin["kind"],
): WorkspaceFile | null {
  const files = items.filter((item) => !item.is_dir);
  const exact = files.find((item) => item.path === path);
  if (exact) return exact;
  if (kind === "agent" && path.startsWith("/workspace/")) {
    // The sandbox reads `/workspace/q3.xlsx` as `q3.xlsx`, not as a `workspace/q3.xlsx`
    // the agent made in a folder of that name. The server matches it the same way.
    const asRead = (value: string) =>
      value.startsWith("/workspace/") ? bare(value).replace(/^workspace\//, "") : bare(value);
    const mounted = files.find((item) => asRead(item.path) === asRead(path));
    if (mounted) return mounted;
  }
  const wanted = bare(path);
  const relative = files.find((item) => bare(item.path) === wanted);
  if (relative || kind !== "agent") return relative ?? null;

  const workspacePath = (value: string) => bare(value).replace(/^workspace\//, "");
  const workspaceWanted = workspacePath(path);
  return files.find((item) => workspacePath(item.path) === workspaceWanted) ?? null;
}
