import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { readOperatorPlan } from "@/lib/operator-plan";
import type { ToolCall } from "@/types";

import { OperatorPlanProposal, TurnOperatorPlan } from "./operator-plan";

const PLAN = {
  title: "Vendor review",
  steps: [
    { kind: "table", name: "Vendors", operation: "reuse", tool: null, arguments: null },
    {
      kind: "routine",
      name: "Digest",
      operation: "new",
      tool: "create_routine",
      arguments: { prompt: "d" },
    },
    {
      kind: "agent",
      name: "Scout",
      operation: "change",
      tool: "publish_agent",
      arguments: { agent_id: "a" },
    },
  ],
};

describe("OperatorPlanProposal", () => {
  it("says which steps the approval stands in for and which ask again", () => {
    render(<OperatorPlanProposal plan={readOperatorPlan({ plan: PLAN }, "2")!} />);
    expect(screen.getByText("Vendor review")).toBeInTheDocument();
    expect(
      screen.getByText("Runs without asking again once you approve the plan"),
    ).toBeInTheDocument();
    expect(screen.getByText("Asks again when it runs")).toBeInTheDocument();
    expect(screen.getByText("Reuse")).toBeInTheDocument();
  });

  it("claims nothing about coverage the server did not state", () => {
    render(<OperatorPlanProposal plan={readOperatorPlan({ plan: PLAN })!} />);
    expect(screen.queryByText("Asks again when it runs")).not.toBeInTheDocument();
  });
});

describe("TurnOperatorPlan", () => {
  const answer = JSON.stringify({
    ...PLAN,
    steps: PLAN.steps.map((step, index) => ({ ...step, number: index + 1, covered: index === 1 })),
  });
  const calls: ToolCall[] = [
    {
      id: "p",
      name: "agenticos_propose_plan",
      args: { plan: PLAN },
      status: "completed",
      result: answer,
    },
    {
      id: "r",
      name: "agenticos_create_routine",
      args: { prompt: "d" },
      status: "completed",
      result: "{}",
    },
  ];

  it("is the turn's receipt: what changed, what was reused, and as whom", () => {
    render(<TurnOperatorPlan calls={calls} live={false} />);
    expect(screen.getByRole("region", { name: "Approved plan" })).toBeInTheDocument();
    expect(screen.getByText("Reused table: Vendors")).toBeInTheDocument();
    expect(screen.getByText("New routine: Digest")).toBeInTheDocument();
    expect(
      screen.getByText("These changes ran as you, under the one plan you approved"),
    ).toBeInTheDocument();
  });

  it("draws nothing for a turn without an approved plan", () => {
    const { container } = render(<TurnOperatorPlan calls={calls.slice(1)} live={false} />);
    expect(container).toBeEmptyDOMElement();
  });
});
