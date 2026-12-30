import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { CaseFlip } from "@/types/eval-runs";
import { EvalResult } from "./eval-result";

const state = vi.hoisted(() => ({ verdict: "worse", undecided: 0, flips: [] as unknown[] }));
const answers: Record<string, string> = { old: "It is 4608 net", new: "It is 4800 net" };
vi.mock("@/hooks/use-eval-runs", () => ({
  useEvalRun: () => ({
    run: {
      id: "run",
      agent_id: "agent",
      dataset_name: "Prices",
      status: "completed",
      paired: true,
      cases: 3,
      cost_usd: 0.1,
      arms: [{ id: "new", kind: "version", version: 2 }],
      outcome: {
        candidate_arm_id: "new",
        candidate_undecided: state.undecided,
        candidate_pass_rate: 0.92,
        baseline: null,
        baseline_pass_rate: null,
      },
    },
    isLoading: false,
    error: null,
    refetch: vi.fn(),
  }),
  useEvalComparison: () => ({
    comparison: {
      verdict: state.verdict,
      regressions_confirmed: 1,
      cases: state.flips,
      baseline: { run_id: "before", arm_id: "old" },
      candidate: { run_id: "run", arm_id: "new" },
    },
  }),
  useEvalCases: (_run: string, { arm }: { arm: string }) => ({
    cases: ["c1", "c2", "c3"].map((case_id, index) => ({
      case_id,
      attempts: [{ arm_id: arm, outcome: index > 0, answer: answers[arm] }],
    })),
  }),
}));
vi.mock("@/hooks", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks")>()),
  useAgent: () => ({ agent: undefined }),
}));

const flip = (case_id: string, kind: CaseFlip["flip"], confirmed = true) => ({
  case_id,
  flip: kind,
  confirmed,
  input: `Question ${case_id}`,
});

it("leads with the decision, then shows the broken answer beside the one before it", () => {
  state.flips = [flip("c2", "fixed"), flip("c1", "regression"), flip("c3", "fixed", false)];
  const { container } = render(<EvalResult id="run" />);
  expect(screen.getByText("Worse. Fix 1 question first.")).toBeVisible();
  expect(screen.getByText("1 fixed, 1 broken of 3 questions")).toBeVisible();
  // One different answer nobody confirmed is not a change.
  expect(screen.queryByText("Question c3")).toBeNull();
  expect(container.querySelectorAll("[data-dot-flip]")).toHaveLength(2);
  expect(screen.getByText("4608")).toHaveClass("underline");
  expect(screen.getByText("4800")).toHaveClass("underline");
});

it("compares nothing when both answers say the same", () => {
  state.flips = [flip("c1", "regression")];
  answers.new = "It is 4608 net";
  render(<EvalResult id="run" />);
  expect(screen.getByText("Question c1")).toBeVisible();
  expect(screen.queryByText("Before")).toBeNull();
});

it("does not call a run better while answers still wait for a person", () => {
  state.verdict = "better";
  state.undecided = 2;
  state.flips = [];
  render(<EvalResult id="run" />);
  expect(screen.getByText("Too close to call. Ask more questions.")).toBeVisible();
});
