"use client";

import { toolLookupName } from "@/lib/tool-identity";

import Link from "next/link";
import {
  ArrowUpRight,
  CheckCheck,
  FolderKanban,
  Table2,
  Bot,
  GitBranch,
  BookOpen,
  FileText,
  Library,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { PlatformResults } from "@/components/chat/result-cards/platform-results";
import { ROUTES } from "@/lib/constants";
import { useOwnSession } from "@/hooks/use-own-session";
import { sharedResources } from "@/lib/shared-resources";
import { turnReadings } from "@/lib/turn-readings";
import { isTaskStatus, type DurableTask } from "@/lib/tasks-api";
import type { ToolCall } from "@/types";

type Kind =
  | "project"
  | "table"
  | "task"
  | "record"
  | "agent"
  | "workflow"
  | "skill"
  | "context"
  | "knowledge";

export interface PlatformObject {
  id: string;
  kind: Kind;
  title: string | null;
  href: string;
  status?: string;
  /** The table a task or a record belongs to. */
  tableId?: string;
  /** The first and last revision of a record this turn wrote. */
  revisions?: { from: number; to: number };
  /** A task as the call answered it, until the board itself is read. */
  task?: DurableTask;
}

/** What each platform write makes or changes. */
const WRITES: Record<string, Kind> = {
  agenticos_create_agent_draft: "agent",
  agenticos_update_agent_draft: "agent",
  agenticos_create_workflow_draft: "workflow",
  agenticos_update_workflow_draft: "workflow",
  agenticos_prepare_workflow_draft: "workflow",
  agenticos_create_skill: "skill",
  agenticos_update_skill: "skill",
  agenticos_create_context_file: "context",
  agenticos_update_context_file: "context",
  agenticos_create_project: "project",
  agenticos_update_project: "project",
  agenticos_create_virtual_table: "table",
  agenticos_update_virtual_table_schema: "table",
  agenticos_create_task: "task",
  agenticos_update_task: "task",
  agenticos_add_virtual_table_record: "record",
  agenticos_update_virtual_table_record: "record",
  agenticos_upsert_virtual_table_record: "record",
  agenticos_create_knowledge_base: "knowledge",
};

/** Writes answered with a file's own row: the base they filled is in the arguments. */
const FILLS = new Set([
  "agenticos_add_document",
  "agenticos_import_project_files_into_knowledge_base",
]);

const UUID = /^[0-9a-f-]{36}$/i;

function uuid(value: unknown): string | null {
  return typeof value === "string" && UUID.test(value) ? value : null;
}

function text(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

function object(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? Object.fromEntries(Object.entries(value))
    : null;
}

function response(call: ToolCall): Record<string, unknown> | null {
  if (call.status !== "completed") return null;
  let value: unknown = call.result;
  if (typeof value === "string") {
    try {
      value = JSON.parse(value);
    } catch (error) {
      if (error instanceof SyntaxError) return null;
      throw error;
    }
  }
  return object(value);
}

/** MCP domain refusals arrive as tool output, rather than a transport exception. */
export function platformCallError(call: ToolCall): string | null {
  if (!toolLookupName(call).startsWith("agenticos_")) return null;
  if (typeof call.result === "string" && !/^\s*\{\s*"error"\s*:/.test(call.result)) return null;
  const envelope = object(response(call)?.error);
  return typeof envelope?.message === "string" ? envelope.message : null;
}

/** A task as its write answered it, or null when the answer is not a whole task. */
function writtenTask(data: Record<string, unknown>): DurableTask | null {
  const { id, table_id, board_id, title, status, revision } = data;
  if (
    typeof id !== "string" ||
    typeof table_id !== "string" ||
    typeof board_id !== "string" ||
    typeof title !== "string" ||
    typeof revision !== "number" ||
    !isTaskStatus(status)
  )
    return null;
  return {
    id,
    table_id,
    board_id,
    title,
    status,
    revision,
    description: text(data.description) ?? "",
    assignee_user_id: uuid(data.assignee_user_id),
    assignee_agent_id: uuid(data.assignee_agent_id),
    start_at: text(data.start_at),
    due_at: text(data.due_at),
    next_actor: data.next_actor === "agent" ? "agent" : "user",
    // Only the live task is ever written back, so what a card never shows stays neutral.
    scope: "private",
    scope_id: "",
    conversation_id: null,
    outcome_id: null,
    created_at: text(data.created_at) ?? "",
  };
}

function hrefOf(kind: Kind, id: string, tableId: string | null): string {
  switch (kind) {
    case "agent":
      return ROUTES.AGENT_DETAIL(id);
    case "workflow":
      return ROUTES.WORKFLOW_DETAIL(id);
    case "project":
      return ROUTES.PROJECT_DETAIL(id);
    case "table":
      return ROUTES.TABLE_DETAIL(id);
    case "knowledge":
      return ROUTES.RAG_DETAIL(id);
    case "skill":
      return ROUTES.SKILLS;
    case "context":
      return "/context";
    case "task":
    case "record":
      return ROUTES.TABLE_DETAIL(encodeURIComponent(tableId ?? ""));
  }
}

/**
 * The revisions one record write added, or null when it changed nothing.
 *
 * A write that matches what the record holds answers with the revision it was read
 * at, which is somebody else's: calling it the turn's own would offer to undo it.
 */
function writtenSpan(
  name: string,
  args: unknown,
  revision: number,
): { from: number; to: number } | null {
  if (name === "agenticos_add_virtual_table_record") return { from: revision, to: revision };
  const given = object(args);
  const read = object(given?.update ?? given?.record)?.expected_revision;
  // An upsert that names no revision can only have created the record.
  if (typeof read !== "number") return revision === 1 ? { from: 1, to: 1 } : null;
  if (revision === 1 && name === "agenticos_upsert_virtual_table_record") return { from: 1, to: 1 };
  return revision > read ? { from: read + 1, to: revision } : null;
}

/** Successful platform writes only; error envelopes never become success cards. */
export function platformObjects(calls: ToolCall[]): PlatformObject[] {
  const found = new Map<string, PlatformObject>();
  // A record is named by its table's first text column, which only a table read says.
  const primary = new Map<string, string>();
  for (const call of calls) {
    const name = toolLookupName(call);
    const kind = WRITES[name];
    if (!kind && !FILLS.has(name) && name !== "agenticos_get_virtual_table") continue;
    const answer = response(call);
    if (!answer || answer.error) continue;

    if (FILLS.has(name)) {
      const base = uuid(object(call.args)?.kb_id);
      const key = `knowledge:${base}`;
      if (base && !found.has(key))
        found.set(key, {
          id: base,
          kind: "knowledge",
          title: null,
          href: hrefOf("knowledge", base, null),
        });
      continue;
    }
    // `prepare_workflow_draft` answers with the workflow and the table made beside it.
    const data = (kind === "workflow" && object(answer.workflow)) || answer;
    if (typeof data.id === "string" && Array.isArray(data.columns)) {
      const column = data.columns.map(object).find((candidate) => candidate?.type === "text");
      if (typeof column?.id === "string") primary.set(data.id, column.id);
    }
    const id = uuid(data.id);
    if (!kind || !id) continue;
    const tableId = text(data.table_id);
    if ((kind === "task" || kind === "record") && tableId === null) continue;

    const key = `${kind}:${id}`;
    const item: PlatformObject = {
      id,
      kind,
      title: text(data.name),
      href: hrefOf(kind, id, tableId),
    };
    if (kind === "agent") item.title ??= text(object(data.draft_spec)?.name);
    if (tableId !== null) item.tableId = tableId;
    if (kind === "task") {
      item.title = text(data.title);
      item.status = text(data.status) ?? undefined;
      item.task = writtenTask(data) ?? undefined;
    }
    if (kind === "record" && tableId !== null) {
      item.title = text(object(data.values)?.[primary.get(tableId) ?? ""]);
      if (typeof data.revision === "number") {
        const span = writtenSpan(name, call.args, data.revision);
        if (span === null) continue;
        const earlier = found.get(key)?.revisions;
        // Somebody wrote between two of the turn's writes: undoing past them would
        // take their change too, so only the later write counts.
        item.revisions =
          earlier && earlier.to === span.from - 1 ? { from: earlier.from, to: span.to } : span;
      }
    }
    found.set(key, item);
  }
  return [...found.values()];
}

/**
 * What a turn made or changed on the platform.
 *
 * Signed in, each is drawn as the object itself, read as it is now. A visitor on a
 * shared page has no session to read it with and gets its name and kind.
 */
export function PlatformObjects({ calls }: { calls: ToolCall[] }) {
  const own = useOwnSession();
  const items = platformObjects(calls);
  if (own)
    return (
      <PlatformResults
        items={items}
        access={sharedResources(calls)}
        readings={turnReadings(calls)}
      />
    );
  return <PlatformTiles items={items} />;
}

export function PlatformTiles({ items }: { items: PlatformObject[] }) {
  const t = useTranslations("chat.platformObjects");
  const tasks = useTranslations("durableTasks");
  if (!items.length) return null;
  return (
    <div className="grid max-w-2xl gap-2 sm:grid-cols-2">
      {items.map((item) => {
        const icons = {
          project: FolderKanban,
          table: Table2,
          task: CheckCheck,
          record: CheckCheck,
          agent: Bot,
          workflow: GitBranch,
          skill: BookOpen,
          context: FileText,
          knowledge: Library,
        };
        const Icon = icons[item.kind];
        const knownStatus = isTaskStatus(item.status);
        return (
          <Link
            key={`${item.kind}:${item.id}`}
            href={item.href}
            className="group border-foreground/10 bg-muted/20 hover:border-foreground/20 hover:bg-muted/40 focus-visible:ring-ring step-in flex min-w-0 items-start gap-3 rounded-xl border p-3 transition-colors focus-visible:ring-2 motion-reduce:animate-none"
          >
            <span className="bg-foreground/5 text-muted-foreground grid size-9 shrink-0 place-items-center rounded-lg">
              <Icon className="size-4" aria-hidden />
            </span>
            <span className="min-w-0 flex-1">
              <span className="text-muted-foreground block text-[11px]">{t(item.kind)}</span>
              <span className="text-foreground mt-0.5 block truncate text-sm font-medium">
                {item.title ?? t(item.kind)}
              </span>
              {knownStatus && (
                <span className="text-muted-foreground mt-1 block text-xs">
                  {tasks(`status.${item.status}`)}
                </span>
              )}
            </span>
            <ArrowUpRight
              className="text-muted-foreground mt-1 size-3.5 shrink-0 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 motion-reduce:transform-none"
              aria-hidden
            />
          </Link>
        );
      })}
    </div>
  );
}
