import { QueryClient, QueryClientProvider, queryOptions } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { askedOne, useLatestAnswers } from "./use-latest-answers";

const state = vi.hoisted(() => ({
  runs: [] as unknown[],
  cases: {} as Record<string, unknown[]>,
  asked: vi.fn(),
}));
vi.mock("@/hooks/use-eval-runs", () => ({
  useDatasetEvalRuns: () => ({ runs: state.runs }),
  evalCasesQuery: (runId: string, options: { enabled?: boolean }) => {
    state.asked(runId, options);
    return queryOptions({
      queryKey: ["cases", runId],
      queryFn: () => ({ items: state.cases[runId] ?? [] }),
      enabled: options.enabled,
    });
  },
}));

const RUN = {
  id: "run-2",
  agent_id: "agent-1",
  status: "completed",
  cases: 2,
  arms: [
    { id: "base", role: "baseline" },
    { id: "new", role: "candidate" },
  ],
};
const attempt = (arm_id: string, number: number, answer: string | null, outcome = true) => ({
  arm_id,
  attempt: number,
  outcome,
  answer,
  error: null,
});

function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  state.runs = [{ ...RUN, id: "run-3", status: "running" }, RUN];
  state.cases = {};
  state.asked.mockReset();
});

it("keeps the tested side's last attempt from the newest finished run", async () => {
  state.cases["run-2"] = [
    {
      case_id: "c1",
      attempts: [
        attempt("base", 3, "old side"),
        attempt("new", 2, "second", false),
        attempt("new", 1, "first"),
      ],
    },
    { case_id: "c2", attempts: [attempt("base", 1, "old side")] },
  ];
  const { result } = renderHook(() => useLatestAnswers("d1", ["c1", "c2"]), { wrapper });
  await waitFor(() => expect(result.current.size).toBe(1));
  expect(state.asked).toHaveBeenCalledWith(
    "run-2",
    expect.objectContaining({ arm: "new", caseIds: ["c1", "c2"], enabled: true }),
  );
  expect([...result.current]).toEqual([
    ["c1", { agentId: "agent-1", passed: false, answer: "second", error: null }],
  ]);
});

it("puts one question asked again over the whole run before it", async () => {
  state.runs = [
    { ...RUN, id: "again", cases: 1 },
    { ...RUN, id: "baseline-only", cases: 1, arms: [{ id: "base", role: "baseline" }] },
    { ...RUN, id: "elsewhere", cases: 1, agent_id: "agent-2" },
    RUN,
    { ...RUN, id: "older" },
  ];
  state.cases = {
    again: [{ case_id: "c1", attempts: [attempt("new", 1, "now right")] }],
    "run-2": [
      { case_id: "c1", attempts: [attempt("new", 1, "was wrong", false)] },
      { case_id: "c2", attempts: [attempt("new", 1, "fine")] },
    ],
  };
  const { result } = renderHook(() => useLatestAnswers("d1", ["c1", "c2"], { caseCount: 2 }), {
    wrapper,
  });
  await waitFor(() => expect(result.current.get("c1")?.answer).toBe("now right"));
  expect(result.current.get("c2")?.answer).toBe("fine");
  const asked = new Set(state.asked.mock.calls.map(([run]) => run as string));
  expect([...asked].sort()).toEqual(["again", "run-2"]);
});

it("has no answers, and asks for none, while no run has finished or runs may not be read", () => {
  const { result, rerender } = renderHook(
    ({ enabled }: { enabled: boolean }) => useLatestAnswers("d1", ["c1"], { enabled }),
    { wrapper, initialProps: { enabled: false } },
  );
  expect(result.current.size).toBe(0);
  state.runs = [];
  rerender({ enabled: true });
  expect(result.current.size).toBe(0);
  expect(state.asked).not.toHaveBeenCalled();
});

it("tells one question asked again from a dataset that only holds one", () => {
  expect(askedOne({ cases: 1 }, 5)).toBe(true);
  expect(askedOne({ cases: 1 }, 1)).toBe(false);
  expect(askedOne({ cases: 5 }, 5)).toBe(false);
});
