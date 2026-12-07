/**
 * The console's half of a page's App task (#3712): what the page may know of the
 * task it is working in, and what it may ask the console to do with it.
 *
 * The page never reaches the network and never holds a credential or a storage
 * address. It reads a snapshot of the task - its answers, the names of its input
 * files and of the files its runs delivered - and asks, by message, to save its
 * answers, to have the person choose files, to take one out, or to open one. The
 * console does each as the person viewing it, through the task's own routes, which
 * check the task's Project (or that the person created a personal task) every time.
 */

import type { AppTask, AppTaskFile } from "@/types/app-task";

/** What the page posts when it starts listening for its task. */
export const TASK_HELLO = "agenticos:task-hello";

/** What the console posts: the task as the page may know it, or null with none open. */
export const TASK = "agenticos:task";

/** What the page posts to ask for something done with its task. */
export const TASK_REQUEST = "agenticos:task-request";

/** What the console posts back about one request. */
export const TASK_REPLY = "agenticos:task-reply";

/** The longest request id and field name a page sends; a longer one is not the page's own script. */
const MAX_TEXT = 200;

/** The most bytes of answers a page may save - `MAX_STATE_BYTES` on the server. */
export const MAX_STATE_BYTES = 64 * 1024;

/** One thing the page asks for. Nothing in it is trusted until it is checked against the task. */
export type TaskRequest =
  | { id: string; op: "save"; state: Record<string, unknown>; confirmed: boolean }
  | { id: string; op: "choose"; field: string; multiple: boolean }
  | { id: string; op: "remove"; file: string }
  | { id: string; op: "open"; file: string; download: boolean };

/** Why the console did not do what the page asked: a code the page words itself. */
export type TaskRefusal =
  | "no_task"
  | "read_only"
  | "cancelled"
  | "busy"
  | "unknown_file"
  | "conflict"
  | "too_large"
  | "invalid"
  | "failed";

function fromFrame(event: MessageEvent, frame: HTMLIFrameElement | null, nonce: string) {
  if (frame === null || nonce === "" || event.source !== frame.contentWindow) return null;
  const data: unknown = event.data;
  if (typeof data !== "object" || data === null) return null;
  const message = data as Record<string, unknown>;
  return message.n === nonce ? message : null;
}

/** Whether this message is the page, in this load of it, saying it listens for its task. */
export function taskHelloFrom(
  event: MessageEvent,
  frame: HTMLIFrameElement | null,
  nonce: string,
): boolean {
  return fromFrame(event, frame, nonce)?.type === TASK_HELLO;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function text(value: unknown): value is string {
  return typeof value === "string" && value !== "" && value.length <= MAX_TEXT;
}

/**
 * The request a message from this frame makes, or null for anything else.
 *
 * The same checks as a run request: the frame's own window, the nonce of this load,
 * and exactly the shape of one of the four requests - anything else is dropped
 * without an answer, so nothing a stranger posts is echoed back.
 */
export function taskRequestFrom(
  event: MessageEvent,
  frame: HTMLIFrameElement | null,
  nonce: string,
): TaskRequest | null {
  const message = fromFrame(event, frame, nonce);
  if (message === null || message.type !== TASK_REQUEST || !text(message.id)) return null;
  const id = message.id;
  switch (message.op) {
    case "save":
      return isRecord(message.state)
        ? { id, op: "save", state: message.state, confirmed: message.confirmed === true }
        : null;
    case "choose":
      return text(message.field)
        ? { id, op: "choose", field: message.field, multiple: message.multiple === true }
        : null;
    case "remove":
      return text(message.file) ? { id, op: "remove", file: message.file } : null;
    case "open":
      return text(message.file)
        ? { id, op: "open", file: message.file, download: message.download === true }
        : null;
    default:
      return null;
  }
}

/** A file as the page may name it: never where it is kept. */
export interface PageTaskFile {
  id: string;
  name: string;
  content_type: string;
  size: number;
  available: boolean;
}

/** The task as the page may know it. */
export interface PageTask {
  id: string;
  title: string;
  status: string;
  revision: number;
  /** Where its originals and results are kept; a Project is named, never addressed. */
  destination: { kind: "project"; project: string | null; folder: string } | { kind: "personal" };
  state: Record<string, unknown>;
  state_version: number;
  /** The person may save answers, add files and start runs; otherwise the page only reads. */
  can_continue: boolean;
  /** The current revision's inputs, by the field each was given for. */
  inputs: (PageTaskFile & { field: string })[];
  /** What the task's runs delivered, the newest last. */
  results: (PageTaskFile & { run_id: string | null })[];
}

function pageFile(file: AppTaskFile): PageTaskFile {
  return {
    id: file.id,
    name: file.filename,
    content_type: file.content_type,
    size: file.byte_size,
    available: file.available,
  };
}

/** The task for the page: its answers and the names of its files, nothing that grants a read. */
export function pageTask(task: AppTask, projectName: string | null): PageTask {
  return {
    id: task.id,
    title: task.title,
    status: task.status,
    revision: task.revision,
    destination:
      task.project_id !== null && task.folder !== null
        ? { kind: "project", project: projectName, folder: task.folder }
        : { kind: "personal" },
    state: task.state,
    state_version: task.state_version,
    can_continue: task.can_continue,
    inputs: task.inputs
      .filter((file) => file.superseded_in === null && file.field !== null)
      .map((file) => ({ ...pageFile(file), field: file.field ?? "" })),
    results: task.deliverables.map((file) => ({
      ...pageFile(file),
      run_id: file.workflow_run_id,
    })),
  };
}

/** The current revision's inputs given for `field`, by id. */
export function currentInputs(task: AppTask, field: string): Map<string, AppTaskFile> {
  return new Map(
    task.inputs
      .filter((file) => file.superseded_in === null && file.field === field)
      .map((file) => [file.id, file]),
  );
}

/** Any file of the task the page may name: a current input or a delivered file. */
export function taskFile(task: AppTask, id: string): AppTaskFile | null {
  return (
    task.inputs.find((file) => file.id === id && file.superseded_in === null) ??
    task.deliverables.find((file) => file.id === id) ??
    null
  );
}

/** The size answers take as the server measures them: compact JSON, in UTF-8 bytes. */
export function stateBytes(state: Record<string, unknown>): number {
  return new TextEncoder().encode(JSON.stringify(state)).length;
}

export function taskMessage(nonce: string, task: PageTask | null) {
  return { type: TASK, n: nonce, task };
}

export function taskReply(nonce: string, id: string, value: unknown) {
  return { type: TASK_REPLY, n: nonce, id, ok: true, value };
}

export function taskRefusal(nonce: string, id: string, reason: TaskRefusal) {
  return { type: TASK_REPLY, n: nonce, id, ok: false, reason };
}
