/**
 * An existing file an agent or an App shows as a card (#3686, #3712).
 *
 * The card names the file where it is kept - a project, or one agent workspace -
 * and its path there; it is not a copy and grants nothing. Every read goes through
 * that origin's own routes, which check the reader's access each time, so the
 * card and Files open the same stored file under the same rules, and a revoked
 * grant or a deleted file is refused the way Files refuses it.
 */

import { listProjectFiles } from "./projects-api";
import { qk } from "./query-keys";
import {
  readWorkspaceFiles,
  type WorkspaceFile,
  type WorkspaceFiles,
} from "./sandbox-workspaces-api";
import type { FileSource } from "./workspace-files";

export type PresentedFileOrigin =
  | { readonly kind: "agent"; readonly workspace_id: string }
  | { readonly kind: "project"; readonly project_id: string };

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

export function presentedFileSource(
  file: PresentedFile,
): Exclude<FileSource, { kind: "local" | "conversation" }> {
  return file.origin.kind === "project"
    ? { kind: "project", id: file.origin.project_id }
    : { kind: "workspace", id: file.origin.workspace_id };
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
  return {
    queryKey: qk.sandboxWorkspaces.files(where.workspace_id),
    queryFn: () => readWorkspaceFiles(where.workspace_id),
  };
}

function bare(path: string): string {
  return path.replace(/^\.\//, "").replace(/^\/+/, "");
}

/**
 * The listing's entry for this file. A backend may spell a path with or without
 * a leading slash or its mount root (`/workspace/x`), so an exact match wins, then
 * the same path with the root removed - never a different file that only shares
 * its name.
 */
export function listedEntry(items: readonly WorkspaceFile[], path: string): WorkspaceFile | null {
  const files = items.filter((item) => !item.is_dir);
  const exact = files.find((item) => item.path === path);
  if (exact) return exact;
  const wanted = bare(path);
  return (
    files.find((item) => bare(item.path) === wanted) ??
    files.find(
      (item) => wanted.endsWith(`/${bare(item.path)}`) || bare(item.path).endsWith(`/${wanted}`),
    ) ??
    null
  );
}
