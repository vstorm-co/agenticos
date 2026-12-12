import { describe, expect, it } from "vitest";

import type { ToolCall } from "@/types";

import { OPERATOR_PLAN_TOOL, planProgress, readOperatorPlan, turnPlans } from "./operator-plan";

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

  it("never gives a step listed without arguments a call by its tool's name", () => {
    const view = call(
      "agenticos_create_virtual_table_view",
      { name: "Board" },
      { status: "running" },
    );
    expect(planProgress(plan, [view], never)[2]?.status).toBe("pending");
  });

  it("matches an awaited id by its presence and the rest exactly", () => {
    const awaiting = readOperatorPlan({
      plan: {
        ...PLAN,
        steps: [
          {
            kind: "view",
            name: "Board",
            operation: "new",
            tool: "create_virtual_table_view",
            arguments: { name: "Board" },
            awaits: ["table_id"],
          },
        ],
      },
    })!;
    const made = call("agenticos_create_virtual_table_view", { name: "Board", table_id: "t1" });
    const missing = call("agenticos_create_virtual_table_view", { name: "Board" });
    const extra = call("agenticos_create_virtual_table_view", {
      name: "Board",
      table_id: "t1",
      kind: "kanban",
    });
    const renamed = call("agenticos_create_virtual_table_view", { name: "Other", table_id: "t1" });
    expect(planProgress(awaiting, [made], never)[0]?.status).toBe("completed");
    for (const wrong of [missing, extra, renamed]) {
      expect(planProgress(awaiting, [wrong], never)[0]?.status).toBe("pending");
    }
  });

  it("never takes a call the server recorded under another plan", () => {
    const routine = call("agenticos_create_routine", ARGS, { plan_approval_id: "other" });
    expect(planProgress(plan, [routine], never, "this")[1]?.status).toBe("pending");
    expect(
      planProgress(plan, [{ ...routine, plan_approval_id: "this" }], never, "this")[1]?.status,
    ).toBe("completed");
  });

  it("says a refused or failed call blocked its step", () => {
    const refused = call("agenticos_create_routine", ARGS);
    expect(planProgress(plan, [refused], () => true)[1]?.status).toBe("blocked");
    expect(planProgress(plan, [{ ...refused, status: "error" }], never)[1]?.status).toBe("blocked");
    expect(planProgress(plan, [{ ...refused, status: "unfinished" }], never)[1]?.status).toBe(
      "cancelled",
    );
    expect(planProgress(plan, [{ ...refused, status: "running" }], never)[1]?.status).toBe(
      "in_progress",
    );
  });
});

describe("turnPlans", () => {
  const answer = JSON.stringify({
    ...PLAN,
    steps: PLAN.steps.map((s, i) => ({ ...s, number: i + 1, covered: false })),
  });

  it("finds each approved plan with the calls up to the next one", () => {
    const before = call("agenticos_list_virtual_tables", {});
    const first = call(OPERATOR_PLAN_TOOL, { plan: PLAN }, { id: "p1", result: answer });
    const routine = call("agenticos_create_routine", ARGS);
    const second = call(OPERATOR_PLAN_TOOL, { plan: PLAN }, { id: "p2", result: answer });
    const view = call("agenticos_create_virtual_table_view", { name: "Board" });
    const found = turnPlans([before, first, routine, second, view]);
    expect(found.map((plan) => plan.call.id)).toEqual(["p1", "p2"]);
    expect(found[0]?.after).toEqual([routine]);
    expect(found[1]?.after).toEqual([view]);
  });

  it("skips a rejected plan without hiding the approved one before it", () => {
    const approved = call(OPERATOR_PLAN_TOOL, { plan: PLAN }, { id: "p1", result: answer });
    const routine = call("agenticos_create_routine", ARGS);
    const rejected = call(
      OPERATOR_PLAN_TOOL,
      { plan: PLAN },
      { id: "p2", result: "'x' was not performed: no." },
    );
    const found = turnPlans([approved, routine, rejected]);
    expect(found.map((plan) => plan.call.id)).toEqual(["p1"]);
    expect(found[0]?.after).toEqual([routine, rejected]);
    expect(
      turnPlans([call(OPERATOR_PLAN_TOOL, { plan: PLAN }, { status: "awaiting_approval" })]),
    ).toEqual([]);
  });
});
