import type { PlanStepStatus } from "@/lib/plan-state";
import { toolLookupName } from "@/lib/tool-identity";
import type { ToolCall } from "@/types";

/**
 * The platform tool an operator shows its plan with (#3904), as a run calls it.
 *
 * `agenticos` is the platform server's prefix (`PLATFORM_MCP_NAME` in
 * `backend/app/agents/mcp.py`) and `propose_plan` the tool.
 */
export const OPERATOR_PLAN_TOOL = "agenticos_propose_plan";
export const PLATFORM_PREFIX = "agenticos_";

export type PlanOperation = "new" | "change" | "reuse" | "remove";

export interface OperatorPlanStep {
  number: number;
  kind: string;
  name: string;
  operation: PlanOperation;
  summary: string | null;
  /** The platform tool the step calls, without the server's prefix. */
  tool: string | null;
  arguments: Record<string, unknown> | null;
  /**
   * Whether approving the plan stands in for this step's call. Known from the
   * server only: the tool's answer carries it, and a parked plan's `context`
   * names the covered numbers. `null` where neither said.
   */
  covered: boolean | null;
}

export interface OperatorPlan {
  title: string;
  steps: OperatorPlanStep[];
  weeklyCostUsd: number | null;
}

const OPERATIONS = new Set<PlanOperation>(["new", "change", "reuse", "remove"]);

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function parsed(value: unknown): unknown {
  if (typeof value !== "string") return value;
  try {
    return JSON.parse(value) as unknown;
  } catch {
    // Parsing a string throws only a SyntaxError: text that is not JSON holds no plan.
    return null;
  }
}

/**
 * The plan in a `propose_plan` call's arguments (`{plan: …}`) or its answer, or
 * null for anything that is not one.
 *
 * `covered` names the step numbers the server said the approval covers, for a
 * parked call whose answer does not exist yet.
 */
export function readOperatorPlan(value: unknown, covered?: string | null): OperatorPlan | null {
  const source = record(parsed(value));
  const plan = record(source?.plan) ?? source;
  if (plan === null || typeof plan.title !== "string" || !Array.isArray(plan.steps)) return null;
  const coveredNumbers =
    covered == null ? null : new Set(covered.split(" ").filter((part) => part !== ""));
  const steps: OperatorPlanStep[] = [];
  for (const [index, item] of plan.steps.entries()) {
    const step = record(item);
    if (
      step === null ||
      typeof step.kind !== "string" ||
      typeof step.name !== "string" ||
      typeof step.operation !== "string" ||
      !OPERATIONS.has(step.operation as PlanOperation)
    ) {
      return null;
    }
    const number = typeof step.number === "number" ? step.number : index + 1;
    steps.push({
      number,
      kind: step.kind,
      name: step.name,
      operation: step.operation as PlanOperation,
      summary: typeof step.summary === "string" && step.summary !== "" ? step.summary : null,
      tool: typeof step.tool === "string" ? step.tool : null,
      arguments: record(step.arguments),
      covered:
        typeof step.covered === "boolean"
          ? step.covered
          : coveredNumbers === null
            ? null
            : coveredNumbers.has(String(number)),
    });
  }
  const cost = plan.weekly_cost_usd;
  return {
    title: plan.title,
    steps,
    weeklyCostUsd: typeof cost === "number" && Number.isFinite(cost) ? cost : null,
  };
}

/** JSON with object keys sorted, so two argument sets compare by content. */
function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  const object = record(value);
  if (object === null) return JSON.stringify(value) ?? "null";
  return `{${Object.keys(object)
    .sort()
    .map((key) => `${JSON.stringify(key)}:${canonical(object[key])}`)
    .join(",")}}`;
}

export interface PlanStepProgress {
  step: OperatorPlanStep;
  status: PlanStepStatus;
  /** The call that carried the step out, once one did. */
  call: ToolCall | null;
}

function callStatus(call: ToolCall, failed: (call: ToolCall) => boolean): PlanStepStatus {
  if (call.status === "completed") return failed(call) ? "blocked" : "completed";
  if (call.status === "error") return "blocked";
  if (call.status === "unfinished") return "cancelled";
  return "in_progress";
}

/**
 * Each step of the plan the turn proposed, matched to the call that carried it out.
 *
 * The turn's later platform calls are read in order. A call with the step's tool
 * and exactly its arguments is that step's - the same match the server makes
 * before it lets the plan stand in for the call. A step listed without arguments,
 * whose ids waited on an earlier step, takes the next call of its tool left over.
 * A step that writes nothing (reusing what exists) is done once the plan is.
 *
 * `failed` tells a completed call that answered with a refusal.
 */
export function planProgress(
  plan: OperatorPlan,
  calls: readonly ToolCall[],
  failed: (call: ToolCall) => boolean,
): PlanStepProgress[] {
  const free = calls.filter((call) => toolLookupName(call).startsWith(PLATFORM_PREFIX));
  const taken = new Set<string>();
  const matched = new Map<number, ToolCall>();
  const claim = (step: OperatorPlanStep, exact: boolean) => {
    if (step.tool === null || matched.has(step.number)) return;
    if (exact && step.arguments === null) return;
    const wanted = PLATFORM_PREFIX + step.tool;
    const call = free.find(
      (candidate) =>
        !taken.has(candidate.id) &&
        toolLookupName(candidate) === wanted &&
        (!exact || canonical(candidate.args) === canonical(step.arguments)),
    );
    if (call === undefined) return;
    taken.add(call.id);
    matched.set(step.number, call);
  };
  for (const step of plan.steps) claim(step, true);
  for (const step of plan.steps) if (step.arguments === null) claim(step, false);
  return plan.steps.map((step) => {
    const call = matched.get(step.number) ?? null;
    if (call !== null) return { step, status: callStatus(call, failed), call };
    return { step, status: step.tool === null ? "completed" : "pending", call: null };
  });
}

/**
 * The turn's approved plan and the calls made after it, or null when it proposed none.
 *
 * Read from the tool's answer alone: a plan somebody rejected answers with the
 * refusal sentence, and its arguments are a plan nobody approved.
 */
export function turnPlan(
  calls: readonly ToolCall[],
): { call: ToolCall; plan: OperatorPlan; after: ToolCall[] } | null {
  const index = calls.findLastIndex(
    (call) => toolLookupName(call) === OPERATOR_PLAN_TOOL && call.status === "completed",
  );
  if (index === -1) return null;
  const call = calls[index]!;
  const plan = readOperatorPlan(call.result);
  return plan === null ? null : { call, plan, after: calls.slice(index + 1) };
}
