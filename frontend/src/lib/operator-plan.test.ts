import { describe, expect, it } from "vitest";

import type { ToolCall } from "@/types";

import { OPERATOR_PLAN_TOOL, planProgress, readOperatorPlan, turnPlan } from "./operator-plan";

const ARGS = { agent_id: "a1", prompt: "Vendor digest" };
const PLAN = {
  title: "Vendor review",
  weekly_cost_usd: 1.5,
  steps: [
    { kind: "table", name: "Vendors", operation: "reuse", tool: null, arguments: null },
    { kind: "routine", name: "Digest", operation: "new", tool: "create_routine", arguments: ARGS },
    {
      kind: "view",
      name: "Board",
      operation: "new",
      tool: "create_virtual_table_view",
      arguments: null,
    },
  ],
};

function call(
  name: string,
  args: Record<string, unknown>,
  overrides: Partial<ToolCall> = {},
): ToolCall {
  return { id: `${name}-${JSON.stringify(args)}`, name, args, status: "completed", ...overrides };
}

describe("readOperatorPlan", () => {
  it("reads the server's answer with its covered flags", () => {
    const answer = {
      ...PLAN,
      steps: PLAN.steps.map((step, index) => ({
        ...step,
        number: index + 1,
        covered: index === 1,
      })),
    };
    const plan = readOperatorPlan(JSON.stringify(answer));
    expect(plan?.steps.map((step) => step.covered)).toEqual([false, true, false]);
    expect(plan?.weeklyCostUsd).toBe(1.5);
  });

  it("reads a parked call's arguments with the numbers its context names", () => {
    const plan = readOperatorPlan({ plan: PLAN }, "2");
    expect(plan?.steps.map((step) => [step.number, step.covered])).toEqual([
      [1, false],
      [2, true],
      [3, false],
    ]);
    expect(readOperatorPlan({ plan: PLAN })?.steps[1]?.covered).toBeNull();
  });

  it("is null for anything that is not a plan", () => {
    expect(readOperatorPlan("'agenticos_propose_plan' was not performed: rejected.")).toBeNull();
    expect(readOperatorPlan({ plan: { title: "x", steps: [{ kind: "a" }] } })).toBeNull();
    expect(
      readOperatorPlan({ plan: { ...PLAN, steps: [{ ...PLAN.steps[0], operation: "burn" }] } }),
    ).toBeNull();
  });
});

describe("planProgress", () => {
  const plan = readOperatorPlan({ plan: PLAN })!;
  const never = () => false;

  it("ticks a step off with the call that has its tool and exactly its arguments", () => {
    const reordered = { prompt: "Vendor digest", agent_id: "a1" };
    const steps = planProgress(plan, [call("agenticos_create_routine", reordered)], never);
    expect(steps.map((step) => step.status)).toEqual(["completed", "completed", "pending"]);
  });

  it("compares list arguments in order, so a reordered list is a changed argument", () => {
    const listed = readOperatorPlan({
      plan: {
        ...PLAN,
        steps: [{ ...PLAN.steps[1], arguments: { ...ARGS, days: ["mon", "fri"] } }],
      },
    })!;
    const same = call("agenticos_create_routine", { ...ARGS, days: ["mon", "fri"] });
    const swapped = call("agenticos_create_routine", { ...ARGS, days: ["fri", "mon"] });
    expect(planProgress(listed, [same], never)[0]?.status).toBe("completed");
    expect(planProgress(listed, [swapped], never)[0]?.status).toBe("pending");
  });

  it("leaves a step whose call changed an argument pending", () => {
    const changed = call("agenticos_create_routine", { ...ARGS, prompt: "Other" });
    expect(planProgress(plan, [changed], never)[1]?.status).toBe("pending");
  });

  it("gives a step listed without arguments the next call of its tool", () => {
    const view = call(
      "agenticos_create_virtual_table_view",
      { name: "Board" },
      { status: "running" },
    );
    expect(planProgress(plan, [view], never)[2]?.status).toBe("in_progress");
  });

  it("says a refused or failed call blocked its step", () => {
    const refused = call("agenticos_create_routine", ARGS);
    expect(planProgress(plan, [refused], () => true)[1]?.status).toBe("blocked");
    expect(planProgress(plan, [{ ...refused, status: "error" }], never)[1]?.status).toBe("blocked");
    expect(planProgress(plan, [{ ...refused, status: "unfinished" }], never)[1]?.status).toBe(
      "cancelled",
    );
  });
});

describe("turnPlan", () => {
  it("finds the approved plan and the calls after it", () => {
    const answer = JSON.stringify({
      ...PLAN,
      steps: PLAN.steps.map((s, i) => ({ ...s, number: i + 1, covered: false })),
    });
    const before = call("agenticos_list_virtual_tables", {});
    const proposed = call(OPERATOR_PLAN_TOOL, { plan: PLAN }, { result: answer });
    const after = call("agenticos_create_routine", ARGS);
    const found = turnPlan([before, proposed, after]);
    expect(found?.plan.title).toBe("Vendor review");
    expect(found?.after).toEqual([after]);
  });

  it("finds nothing for a rejected plan, whose arguments nobody approved", () => {
    const rejected = call(
      OPERATOR_PLAN_TOOL,
      { plan: PLAN },
      { result: "'x' was not performed: no." },
    );
    expect(turnPlan([rejected])).toBeNull();
    expect(
      turnPlan([call(OPERATOR_PLAN_TOOL, { plan: PLAN }, { status: "awaiting_approval" })]),
    ).toBeNull();
  });
});
