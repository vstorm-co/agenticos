import { describe, expect, it } from "vitest";

import type { ToolCall } from "@/types";
import { turnReadings } from "./turn-readings";

const ID = "11111111-1111-4111-8111-111111111111";
const call = (name: string, result: unknown, status: ToolCall["status"] = "completed") =>
  ({ id: name, name, args: {}, result, status }) as ToolCall;

describe("turnReadings", () => {
  it("collects the runs once each and notes that costs were read", () => {
    expect(
      turnReadings([
        call("agenticos_run_workflow", JSON.stringify({ id: ID, status: "running" })),
        call("agenticos_get_workflow_execution", {
          id: ID,
          status: "failed",
          error: { code: "x" },
        }),
        call("agenticos_get_eval_run", { id: ID, status: "completed" }),
        call("agenticos_get_spend", { month_to_date_usd: "1" }),
      ]),
    ).toEqual({ workflowRuns: [ID], evalRuns: [ID], spend: true });
  });

  it("ignores refusals, unfinished calls and answers that are not an object", () => {
    expect(
      turnReadings([
        call("agenticos_get_spend", { error: { code: "FORBIDDEN" } }),
        call("agenticos_run_workflow", { error: { code: "FORBIDDEN" } }),
        call("agenticos_run_workflow", { id: ID }, "running"),
        call("agenticos_get_eval_run", "not json"),
        call("agenticos_get_eval_run", { id: "../elsewhere" }),
        call("other_tool", { id: ID }),
      ]),
    ).toEqual({ workflowRuns: [], evalRuns: [], spend: false });
  });
});
