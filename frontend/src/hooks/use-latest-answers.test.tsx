import { renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { useLatestAnswers } from "./use-latest-answers";

const state = vi.hoisted(() => ({ runs: [] as unknown[], cases: [] as unknown[], asked: vi.fn() }));
vi.mock("@/hooks/use-eval-runs", () => ({
  useDatasetEvalRuns: () => ({ runs: state.runs }),
  useEvalCases: (runId: string, options: unknown) => {
    state.asked(runId, options);
    return { cases: state.cases };
  },
}));

const RUN = {
  id: "run-2",
  agent_id: "agent-1",
  status: "completed",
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

beforeEach(() => {
  state.runs = [{ ...RUN, id: "run-3", status: "running" }, RUN];
  state.cases = [];
  state.asked.mockReset();
});

it("keeps the tested side's last attempt from the newest finished run", () => {
  state.cases = [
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
  const { result } = renderHook(() => useLatestAnswers("d1", ["c1", "c2"]));
  expect(state.asked).toHaveBeenCalledWith(
    "run-2",
    expect.objectContaining({ arm: "new", caseIds: ["c1", "c2"], enabled: true }),
  );
  expect([...result.current]).toEqual([
    ["c1", { agentId: "agent-1", passed: false, answer: "second", error: null }],
  ]);
});

it("has no answers, and asks for none, while no run has finished", () => {
  state.runs = [];
  const { result } = renderHook(() => useLatestAnswers("d1", ["c1"]));
  expect(result.current.size).toBe(0);
  expect(state.asked).toHaveBeenCalledWith("", expect.objectContaining({ enabled: false }));
});
