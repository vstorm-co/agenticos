import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { versionSteps } from "@/components/evals/version-steps";
import { arm, evalRun } from "@/test-utils/eval-runs";
import type { DatasetCase } from "@/types/datasets";
import { VersionResults } from "./version-results";

const answer = (passed: boolean) => ({ agentId: "a", passed, answer: "ok", error: null });
vi.mock("@/hooks/use-latest-answers", () => ({
  useAnswersBy: () => [new Map([["c1", answer(false)]]), new Map([["c1", answer(true)]])],
}));

const item = {
  id: "r1",
  case_id: "c1",
  input: "How long?",
  reference_answer: "30 days",
  counter_example: null,
} as DatasetCase;

it("puts every question against every version, and opens one", async () => {
  const open = vi.fn();
  const add = vi.fn();
  const steps = versionSteps([
    evalRun(),
    evalRun({
      id: "run-0",
      created_at: "2026-10-12T10:00:00Z",
      arms: [arm({ version_number: 6 })],
    }),
  ]);
  const { rerender } = render(
    <VersionResults
      cases={[item, { ...item, id: "r2", case_id: "c2", input: "Hidden", masked: true }]}
      steps={steps}
      onOpen={open}
      onAdd={add}
    />,
  );
  const row = screen.getAllByRole("row")[1]!;
  expect(within(row).getByRole("img", { name: "Wrong" })).toBeInTheDocument();
  expect(within(row).getByRole("img", { name: "Right" })).toBeInTheDocument();
  expect(screen.getAllByTitle("Not asked")).toHaveLength(2);
  expect(screen.getAllByText("30 days")).toHaveLength(1);
  expect(screen.getAllByRole("definition")).toHaveLength(2);
  expect(
    within(screen.getAllByRole("row")[0]!)
      .getAllByRole("link")
      .map((link) => link.getAttribute("href")),
  ).toEqual(["/agents/agent-1/evals/run-0", "/agents/agent-1/evals/run-1"]);
  await userEvent.click(within(row).getByText("How long?"));
  expect(open).toHaveBeenCalledWith(item);
  await userEvent.click(screen.getByRole("button", { name: "Add another question" }));
  expect(add).toHaveBeenCalledOnce();
  rerender(<VersionResults cases={[item]} steps={steps} onOpen={open} />);
  expect(screen.queryByRole("button", { name: "Add another question" })).toBeNull();
});
