import { expect, it } from "vitest";

import type { ChatMessage, MessagePart, ToolCall } from "@/types";

import { answerMood, endedWithAnswer } from "./answer-mood";

const answer = (overrides: Partial<ChatMessage> = {}): ChatMessage => ({
  id: "m-1",
  role: "assistant",
  content: "",
  timestamp: new Date(0),
  isStreaming: true,
  ...overrides,
});
const calling = (name: string, status: ToolCall["status"] = "running"): MessagePart[] => [
  { id: "p-0", type: "text", content: "Let me look." },
  { id: "p-1", type: "tool", toolCall: { id: "c-1", name, args: {}, status } },
];

it("thinks until something is written, then writes", () => {
  expect(answerMood(answer())).toBe("thinking");
  expect(answerMood(answer({ parts: [{ id: "p", type: "thinking", content: "Hm" }] }))).toBe(
    "thinking",
  );
  expect(answerMood(answer({ parts: [{ id: "p", type: "text", content: "" }] }))).toBe("thinking");
  expect(answerMood(answer({ parts: [{ id: "p", type: "text", content: "Hi" }] }))).toBe("writing");
});

it.each(["search_knowledge", "read_file", "agenticos_list_agents", "web_search", "fetch"])(
  "reads while %s runs",
  (name) => expect(answerMood(answer({ parts: calling(name) }))).toBe("reading"),
);

it.each(["update_record", "run_python", "readiness"])("works while %s runs", (name) =>
  expect(answerMood(answer({ parts: calling(name) }))).toBe("working"),
);

it("thinks again once a call has answered", () => {
  expect(answerMood(answer({ parts: calling("read_file", "completed") }))).toBe("thinking");
});

it("looks at the person it waits for", () => {
  expect(answerMood(answer({ parts: calling("send_mail", "awaiting_approval") }))).toBe("waiting");
  expect(answerMood(answer({ parts: calling("ask_user", "awaiting_answer") }))).toBe("waiting");
  expect(answerMood(answer({ isStreaming: false, runWaitingFor: "approval" }))).toBe("waiting");
});

it("droops over a run that failed, and wears its plain face once done", () => {
  expect(answerMood(answer({ isStreaming: false, runFailed: true }))).toBe("failed");
  expect(answerMood(answer({ isStreaming: false, runError: "It broke" }))).toBe("failed");
  expect(answerMood(answer({ isStreaming: false }))).toBeUndefined();
});

it("sleeps over a spent budget, which is a pause rather than a failure", () => {
  const spent = answer({ isStreaming: false, runFailed: true, runOverBudget: true });
  expect(answerMood(spent)).toBe("asleep");
});

it("sits once its person stopped it", () => {
  expect(answerMood(answer({ isStreaming: false, wasStopped: true }))).toBe("stopped");
});

it("takes a run-up when a call came back with an error and the run goes on", () => {
  expect(answerMood(answer({ parts: calling("read_file", "error") }))).toBe("retrying");
});

it("ended with an answer only when nothing cut it short", () => {
  expect(endedWithAnswer(undefined)).toBe(false);
  expect(endedWithAnswer(answer({ role: "user", isStreaming: false }))).toBe(false);
  expect(endedWithAnswer(answer())).toBe(false);
  expect(endedWithAnswer(answer({ isStreaming: false, wasStopped: true }))).toBe(false);
  expect(endedWithAnswer(answer({ isStreaming: false }))).toBe(true);
});
