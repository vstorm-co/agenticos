import { renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { useWaitingOnMe, waitingOn } from "./use-waiting-on-me";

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
const deadlines = vi.hoisted(() => ({
  due: [] as { resource_type: string; due_at: string }[],
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
}));
vi.mock("@/hooks/use-housekeeping-findings", () => ({ useDueSoon: () => deadlines }));
const workflowQuestions = vi.hoisted(() => ({
  count: 3,
  isLoading: false,
  error: null as Error | null,
  refetch: vi.fn(),
}));
vi.mock("@/hooks/use-waiting-workflow-questions", () => ({
  useWaitingWorkflowQuestions: () => workflowQuestions,
}));
beforeEach(() => {
  state.allowed = true;
  state.loaded = true;
  state.isLoading = false;
  state.error = null;
  state.suggestions = [{ id: "proposal" }];
  questions.error = null;
  questions.isLoading = false;
  deadlines.due = [];
  deadlines.isLoading = false;
  deadlines.error = null;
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
it("counts what housekeeping will pause or revoke this week, opening the soonest one's list", () => {
  deadlines.due = [
    { resource_type: "knowledge_base", due_at: "2026-12-14T00:00:00Z" },
    { resource_type: "api_key", due_at: "2026-12-12T00:00:00Z" },
  ];
  expect(renderHook(useWaitingOnMe).result.current).toMatchObject({
    deadlines: 2,
    deadlinesHref: "/settings/api-keys?show=review",
  });
  deadlines.due = [];
  expect(renderHook(useWaitingOnMe).result.current.deadlinesHref).toBe("/routines");
});
it("waits for the planned actions and retries their failed read", () => {
  deadlines.isLoading = true;
  expect(renderHook(useWaitingOnMe).result.current.settled).toBe(false);
  deadlines.isLoading = false;
  deadlines.error = new Error("offline");
  const { result } = renderHook(useWaitingOnMe);
  expect(result.current).toMatchObject({ settled: false, failed: true });
  result.current.retry();
  expect(deadlines.refetch).toHaveBeenCalledOnce();
});
it("includes workflow questions and retries only their failed read", () => {
  workflowQuestions.error = new Error("offline");
  const { result } = renderHook(useWaitingOnMe);
  expect(result.current).toMatchObject({ questions: 5, settled: false, failed: true });
  result.current.retry();
  expect(workflowQuestions.refetch).toHaveBeenCalledOnce();
  expect(questions.refetch).not.toHaveBeenCalled();
});
it("lists personal approvals, questions and proposals, omitting zero counts", () => {
  expect(waitingOn(2, { questions: 1, suggestions: 3 })).toEqual([
    ["approvals", 2],
    ["questions", 1],
    ["suggestions", 3],
  ]);
  expect(waitingOn(0, { questions: 0, suggestions: 0 })).toEqual([]);
  expect(waitingOn(0, { questions: 0, suggestions: 0, deadlines: 1 })).toEqual([["deadlines", 1]]);
});
