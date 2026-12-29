import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { EvalRunCard } from "@/components/evals/run-card";
import { arm, evalRun, SUMMARY } from "@/test-utils/eval-runs";
import type { EvalOutcome } from "@/types/eval-runs";

vi.mock("@/components/dashboard/agent-face", () => ({ AgentFace: () => null }));

const OUTCOME: EvalOutcome = {
  candidate_arm_id: "arm-1",
  candidate_crashed: 0,
  verdict: "worse",
  overall: "worse",
  baseline: null,
  regressions_confirmed: 2,
  fixed_confirmed: 1,
  candidate_pass_rate: 0.5,
  baseline_pass_rate: 0.75,
  candidate_first_pass_rate: 0.5,
  baseline_first_pass_rate: 0.75,
  candidate_undecided: 0,
};

it("reads as a comparison: what it was, what it is, and what changed", () => {
  render(
    <EvalRunCard
      agentName="Support"
      run={evalRun({
        outcome: OUTCOME,
        arms: [
          arm({ summary: { ...SUMMARY, pass_rate: 0.5 } }),
          arm({ id: "arm-0", role: "baseline", version_number: 6 }),
        ],
      })}
    />,
  );
  const rates = screen.getAllByRole("definition").map((side) => side.textContent);
  expect(rates).toEqual(["75%", "50%"]);
  expect(screen.getByText("1 fixed")).toHaveClass("text-success-ink");
  expect(screen.getByText("2 broke")).toHaveClass("text-destructive-ink");
  expect(screen.getByRole("link", { name: "See answers" })).toHaveAttribute(
    "href",
    "/agents/agent-1/evals/run-1",
  );
});

it("says a run without a result is still going, and draws no bar", () => {
  render(
    <EvalRunCard
      run={evalRun({
        status: "running",
        arms: [arm({ summary: { ...SUMMARY, pass_rate: null } })],
      })}
    />,
  );
  expect(screen.getByText("Running")).toBeInTheDocument();
  expect(screen.queryByRole("definition")).toBeNull();
  expect(screen.queryByText(/fixed/)).toBeNull();
});

it.each([
  [{ ...OUTCOME, verdict: "better", overall: "better" }, "bg-success"],
  [OUTCOME, "bg-destructive"],
  [{ ...OUTCOME, verdict: "same", overall: "same" }, "bg-foreground/45"],
])("colours the tested side by the verdict", (outcome, tone) => {
  const { container } = render(
    <EvalRunCard run={evalRun({ outcome: outcome as EvalOutcome, arms: [arm()] })} />,
  );
  expect(container.getElementsByClassName(tone).length).toBeGreaterThan(0);
});
