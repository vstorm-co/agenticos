import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { arm, attempt, evalCase, evalRun } from "@/test-utils/eval-runs";
import { LiveCheck } from "./live-check";

const state = vi.hoisted(() => ({ cases: [] as unknown[] }));
vi.mock("@/hooks/use-eval-runs", async (original) => ({
  ...(await original<typeof import("@/hooks/use-eval-runs")>()),
  useEvalCases: () => state,
}));
vi.mock("@/components/dashboard/agent-face", () => ({
  AgentFace: ({ mood }: { mood?: string }) => <i data-testid="face">{mood}</i>,
}));

const squares = () =>
  [...document.querySelectorAll("[data-outcome]")].map((one) => one.getAttribute("data-outcome"));

it("lights a square per question as its answer is graded", () => {
  state.cases = [
    evalCase({ position: 1, attempts: [attempt({ outcome: false })] }),
    evalCase({ case_id: "c0", position: 0, attempts: [attempt()] }),
    evalCase({ case_id: "c2", position: 2, attempts: [] }),
  ];
  render(<LiveCheck run={evalRun({ status: "running", first_done: 2 })} />);
  expect(squares()).toEqual(["true", "false", "null", "null"]);
  expect(screen.getByRole("progressbar", { name: "Cases answered" })).toHaveTextContent("50%");
  expect(screen.getByTestId("face")).toHaveTextContent("reading");
});

it("counts the reruns that confirm it, and starts from nothing", () => {
  state.cases = [];
  const { rerender } = render(
    <LiveCheck run={evalRun({ status: "running", attempts_done: 5, attempts_total: 8 })} />,
  );
  expect(screen.getByRole("progressbar")).toHaveTextContent("25%");
  rerender(
    <LiveCheck
      run={evalRun({ status: "queued", first_done: 0, first_total: 0, attempts_total: 0 })}
    />,
  );
  expect(screen.getByRole("progressbar")).toHaveTextContent("0%");
});

it("ends on the result, even for a run with no side of its own", () => {
  const { rerender } = render(<LiveCheck run={evalRun({ arms: [arm()] })} />);
  expect(screen.getByText("75%")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Done. 1 question to fix." })).toBeInTheDocument();
  rerender(<LiveCheck run={evalRun({ arms: [] })} />);
  expect(screen.getByRole("link", { name: "Done. Every answer was good." })).toBeInTheDocument();
});
