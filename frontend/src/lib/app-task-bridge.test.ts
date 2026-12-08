import { describe, expect, it } from "vitest";

import {
  TASK,
  TASK_HELLO,
  TASK_REPLY,
  TASK_REQUEST,
  currentInputs,
  pageTask,
  stateBytes,
  taskFile,
  taskHelloFrom,
  taskMessage,
  taskRefusal,
  taskReply,
  taskRequestFrom,
} from "./app-task-bridge";
import { appTaskFileFixture, appTaskFixture } from "@/test-utils/app-task";

const frame = document.createElement("iframe");
document.body.append(frame);

function from(data: unknown, source: MessageEventSource | null = frame.contentWindow) {
  return new MessageEvent("message", { data, source });
}

const request = (body: Record<string, unknown>) => ({
  type: TASK_REQUEST,
  n: "n1",
  id: "q1",
  ...body,
});

describe("what the page may say", () => {
  it("hears hello only from this frame, in this load", () => {
    expect(taskHelloFrom(from({ type: TASK_HELLO, n: "n1" }), frame, "n1")).toBe(true);
    expect(taskHelloFrom(from({ type: TASK_HELLO, n: "old" }), frame, "n1")).toBe(false);
    expect(taskHelloFrom(from({ type: TASK_HELLO, n: "n1" }, window), frame, "n1")).toBe(false);
    expect(taskHelloFrom(from({ type: TASK_HELLO, n: "n1" }), null, "n1")).toBe(false);
    expect(taskHelloFrom(from({ type: TASK_HELLO, n: "" }), frame, "")).toBe(false);
  });

  it("reads each of the four requests in exactly its shape", () => {
    expect(taskRequestFrom(from(request({ op: "save", state: { a: 1 } })), frame, "n1")).toEqual({
      id: "q1",
      op: "save",
      state: { a: 1 },
      confirmed: false,
    });
    expect(
      taskRequestFrom(from(request({ op: "choose", field: "docs", multiple: true })), frame, "n1"),
    ).toEqual({ id: "q1", op: "choose", field: "docs", multiple: true });
    expect(taskRequestFrom(from(request({ op: "remove", file: "f1" })), frame, "n1")).toEqual({
      id: "q1",
      op: "remove",
      file: "f1",
    });
    expect(
      taskRequestFrom(from(request({ op: "open", file: "f1", download: true })), frame, "n1"),
    ).toEqual({ id: "q1", op: "open", file: "f1", download: true });
  });

  it("drops anything else without an answer", () => {
    const dropped = [
      request({ op: "save", state: [1] }),
      request({ op: "save", state: null }),
      request({ op: "choose", field: "" }),
      request({ op: "choose", field: "x".repeat(201) }),
      request({ op: "remove", file: 3 }),
      request({ op: "open" }),
      request({ op: "delete", file: "f1" }),
      { ...request({ op: "remove", file: "f1" }), id: "" },
      { ...request({ op: "remove", file: "f1" }), type: "agenticos:run" },
      "agenticos:task-request",
    ];
    for (const data of dropped) expect(taskRequestFrom(from(data), frame, "n1")).toBeNull();
    expect(
      taskRequestFrom(from(request({ op: "remove", file: "f1" }), window), frame, "n1"),
    ).toBeNull();
  });
});

describe("the task as the page knows it", () => {
  const current = appTaskFileFixture();
  const replaced = appTaskFileFixture({ id: "f0", superseded_in: 2 });
  const result = appTaskFileFixture({
    id: "r1",
    role: "deliverable",
    field: null,
    filename: "summary.md",
    workflow_run_id: "run1",
  });
  const task = appTaskFixture({
    state: { step: 2 },
    inputs: [replaced, current],
    deliverables: [result],
  });

  it("names its files, never where they are kept", () => {
    const page = pageTask(task, "Legal");
    expect(page.destination).toEqual({ kind: "project", project: "Legal", folder: task.folder });
    expect(page.inputs).toEqual([
      {
        id: "f1",
        name: "contract.pdf",
        content_type: "application/pdf",
        size: 1200,
        available: true,
        field: "contract",
      },
    ]);
    expect(page.results).toEqual([
      {
        id: "r1",
        name: "summary.md",
        content_type: "application/pdf",
        size: 1200,
        available: true,
        run_id: "run1",
      },
    ]);
    expect(JSON.stringify(page)).not.toContain("Review/Q3");
  });

  it("says a personal task is personal", () => {
    const page = pageTask(appTaskFixture({ project_id: null, folder: null }), null);
    expect(page.destination).toEqual({ kind: "personal" });
  });

  it("finds only current inputs and delivered files by id", () => {
    expect([...currentInputs(task, "contract").keys()]).toEqual(["f1"]);
    expect(currentInputs(task, "other").size).toBe(0);
    expect(taskFile(task, "f1")).toBe(current);
    expect(taskFile(task, "r1")).toBe(result);
    expect(taskFile(task, "f0")).toBeNull();
    expect(taskFile(task, "nope")).toBeNull();
  });

  it("measures answers as the server does: compact JSON in UTF-8 bytes", () => {
    expect(stateBytes({ a: "ż" })).toBe(10);
  });

  it("posts the task, a reply and a refusal under the nonce", () => {
    expect(taskMessage("n1", null)).toEqual({ type: TASK, n: "n1", task: null });
    expect(taskReply("n1", "q1", 3)).toEqual({
      type: TASK_REPLY,
      n: "n1",
      id: "q1",
      ok: true,
      value: 3,
    });
    expect(taskRefusal("n1", "q1", "busy")).toEqual({
      type: TASK_REPLY,
      n: "n1",
      id: "q1",
      ok: false,
      reason: "busy",
    });
  });
});
