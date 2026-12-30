import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";

import type { StepKind } from "@/lib/tool-catalog";
import type { ToolCall } from "@/types";
import { stagesOf, WorkStageRow } from "./work-stages";

const call = (id: string, name: string, status: ToolCall["status"] = "completed"): ToolCall => ({
  id,
  name,
  args: {},
  status,
});
const calls = (kinds: StepKind[]) => kinds.map((kind, index) => call(`c${index}`, kind));
const goals = (kinds: StepKind[]) =>
  stagesOf(calls(kinds), (made) => made.name as StepKind).map((stage) => [
    stage.goal,
    stage.calls.length,
  ]);

it("joins steps that serve one goal, whichever tools they took", () => {
  expect(goals(["read", "search", "web", "write", "edit"])).toEqual([
    ["look", 3],
    ["make", 2],
  ]);
});

it("leaves a short run, a run of one goal and a back-and-forth as steps", () => {
  expect(goals(["read", "write", "shell"])).toEqual([]);
  expect(goals(["read", "read", "read", "read"])).toEqual([]);
  expect(goals(["read", "write", "read", "write"])).toEqual([]);
});

const row = (made: ToolCall[]) =>
  render(
    <WorkStageRow stage={{ goal: "look", calls: made }} mcpServers={[]}>
      <p>the steps</p>
    </WorkStageRow>,
  );

it("opens onto its steps, and names the first of them", async () => {
  row([call("a", "alpha"), call("b", "beta"), call("c", "gamma")]);
  const heading = screen.getByRole("button", { name: /\+1/ });
  expect(heading).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(heading);
  expect(heading).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByText("the steps")).toBeVisible();
});

it("is open by itself while a step waits for the reader", () => {
  row([call("a", "alpha"), call("b", "beta", "awaiting_approval")]);
  expect(screen.getByRole("button")).toHaveAttribute("aria-expanded", "true");
});

it("shows a stage under way, and one that failed", () => {
  const view = row([call("a", "alpha", "running")]);
  expect(screen.getByRole("button", { name: /Running/i })).toBeVisible();
  view.unmount();
  const { container } = row([call("a", "alpha", "error")]);
  expect(container.querySelector(".text-destructive")).toBeInTheDocument();
});
