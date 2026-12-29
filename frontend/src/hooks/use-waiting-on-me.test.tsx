import { renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { runsWaitingOnOthers, useWaitingOnMe, waitingOn } from "./use-waiting-on-me";

const state = vi.hoisted(() => ({
  allowed: true,
  loaded: true,
  suggestions: [{ id: "proposal" }],
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
  enabled: vi.fn(),
}));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => state.allowed, isLoaded: state.loaded }),
}));
vi.mock("@/hooks/use-suggestions", () => ({
  useSuggestions: (enabled: boolean) => {
    state.enabled(enabled);
    return state;
  },
}));
const questions = vi.hoisted(() => ({
  count: 2,
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
}));
vi.mock("@/hooks/use-waiting-chat-questions", () => ({ useWaitingChatQuestions: () => questions }));
const workflowQuestions = vi.hoisted(() => ({
  count: 3,
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
}));
vi.mock("@/hooks/use-waiting-workflow-questions", () => ({
  useWaitingWorkflowQuestions: () => workflowQuestions,
}));
const approvals = vi.hoisted(() => ({
  count: 4,
  decidesAll: false,
  tools: [{ run_id: "r1" }, { run_id: "r1" }, { run_id: "r2" }],
  toolsTotal: 3,
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
}));
vi.mock("@/hooks/use-pending-approvals", () => ({ usePendingApprovals: () => approvals }));
beforeEach(() => {
  approvals.isLoading = false;
  approvals.error = null;
  approvals.toolsTotal = 3;
  state.allowed = true;
  state.loaded = true;
  state.isLoading = false;
  state.error = null;
  state.suggestions = [{ id: "proposal" }];
  questions.error = null;
  questions.isLoading = false;
  workflowQuestions.isLoading = false;
  workflowQuestions.error = null;
  vi.clearAllMocks();
});
it("counts the reader's open Inbox proposals", () => {
  expect(renderHook(useWaitingOnMe).result.current).toMatchObject({
    suggestions: 1,
    settled: true,
    failed: false,
  });
});
it("does not read proposals without permission or count cached proposals", () => {
  state.allowed = false;
  expect(renderHook(useWaitingOnMe).result.current).toMatchObject({
    suggestions: 0,
    questions: 5,
    settled: true,
    failed: false,
  });
  expect(state.enabled).toHaveBeenCalledWith(false);
});
it("waits for permissions and the personal Inbox", () => {
  state.loaded = false;
  expect(renderHook(useWaitingOnMe).result.current.settled).toBe(false);
  state.loaded = true;
  state.isLoading = true;
  expect(renderHook(useWaitingOnMe).result.current.settled).toBe(false);
});
it("keeps a failed read explicit and retries it", () => {
  state.error = new Error("offline");
  const { result } = renderHook(useWaitingOnMe);
  expect(result.current).toMatchObject({ settled: false, failed: true });
  result.current.retry();
  expect(state.refetch).toHaveBeenCalledOnce();
});
it("does not retry a successful read", () => {
  renderHook(useWaitingOnMe).result.current.retry();
  expect(state.refetch).not.toHaveBeenCalled();
});
it("counts questions separately and retries their failed read", () => {
  questions.error = new Error("offline");
  const { result } = renderHook(useWaitingOnMe);
  expect(result.current).toMatchObject({ questions: 5, settled: false, failed: true });
  result.current.retry();
  expect(questions.refetch).toHaveBeenCalledOnce();
});
it("includes workflow questions and retries only their failed read", () => {
  workflowQuestions.error = new Error("offline");
  const { result } = renderHook(useWaitingOnMe);
  expect(result.current).toMatchObject({ questions: 5, settled: false, failed: true });
  result.current.retry();
  expect(workflowQuestions.refetch).toHaveBeenCalledOnce();
  expect(questions.refetch).not.toHaveBeenCalled();
});
it("counts the approvals Inbox lists, and the reader's runs they stand on", () => {
  expect(renderHook(useWaitingOnMe).result.current).toMatchObject({
    approvals: 4,
    decidesAll: false,
    runsToDecide: 2,
  });
});
it("does not guess the runs behind calls that the list leaves out", () => {
  approvals.toolsTotal = 6;
  expect(renderHook(useWaitingOnMe).result.current.runsToDecide).toBeNull();
});
it("waits for the approvals and retries only their failed read", () => {
  approvals.isLoading = true;
  expect(renderHook(useWaitingOnMe).result.current.settled).toBe(false);
  approvals.isLoading = false;
  approvals.error = new Error("offline");
  const { result } = renderHook(useWaitingOnMe);
  expect(result.current).toMatchObject({ settled: false, failed: true });
  result.current.retry();
  expect(approvals.refetch).toHaveBeenCalledOnce();
  expect(questions.refetch).not.toHaveBeenCalled();
});
it("lists personal approvals, questions and proposals, omitting zero counts", () => {
  expect(waitingOn({ approvals: 2, questions: 1, suggestions: 3 })).toEqual([
    ["approvals", 2],
    ["questions", 1],
    ["suggestions", 3],
  ]);
  expect(waitingOn({ approvals: 0, questions: 0, suggestions: 0 })).toEqual([]);
});
it.each([
  ["a reader who may decide none of them", 3, false, 0, 3],
  ["a reader whose own call one of them waits for", 3, false, 1, 2],
  ["a reader who decides for everybody", 3, true, 0, 0],
  ["a list read later than the count", 0, false, 1, 0],
  ["a reader with more calls to decide than the list holds", 6, false, null, 0],
])("counts the runs somebody else has to release for %s", (_who, runs, all, own, expected) => {
  expect(runsWaitingOnOthers(runs, { decidesAll: all, runsToDecide: own })).toBe(expected);
});
