import { toolLookupName } from "@/lib/tool-identity";
import type { ToolCall } from "@/types";

/** What a turn ran or looked up on the platform, as opposed to what it wrote. */
export interface TurnReadings {
  workflowRuns: string[];
  evalRuns: string[];
  /** The turn answered from the organization's costs. */
  spend: boolean;
}

const RUNS: Record<string, "workflowRuns" | "evalRuns"> = {
  agenticos_run_workflow: "workflowRuns",
  agenticos_test_workflow_draft: "workflowRuns",
  agenticos_get_workflow_execution: "workflowRuns",
  agenticos_start_eval_run: "evalRuns",
  agenticos_get_eval_run: "evalRuns",
};

const UUID = /^[0-9a-f-]{36}$/i;

function body(call: ToolCall): Record<string, unknown> | null {
  let value: unknown = call.result;
  if (typeof value === "string") {
    try {
      value = JSON.parse(value);
    } catch {
      return null;
    }
  }
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** The runs and costs a turn's finished platform calls read, once each. */
export function turnReadings(calls: readonly ToolCall[]): TurnReadings {
  const readings: TurnReadings = { workflowRuns: [], evalRuns: [], spend: false };
  for (const call of calls) {
    const name = toolLookupName(call);
    const kind = RUNS[name];
    if ((!kind && name !== "agenticos_get_spend") || call.status !== "completed") continue;
    const answer = body(call);
    if (!answer || (answer.error !== undefined && typeof answer.status !== "string")) continue;
    if (!kind) readings.spend = true;
    else if (
      typeof answer.id === "string" &&
      UUID.test(answer.id) &&
      !readings[kind].includes(answer.id)
    )
      readings[kind].push(answer.id);
  }
  return readings;
}
