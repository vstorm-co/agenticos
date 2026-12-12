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
  /** The platform tool the step calls, without the server's prefix; none for a reuse. */
  tool: string | null;
  /** The arguments known when the plan was made: all of them, but those in `awaits`. */
  arguments: Record<string, unknown> | null;
  /** Arguments an earlier step's result supplies, such as a new table's id. */
  awaits: string[];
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
      awaits: Array.isArray(step.awaits)
        ? step.awaits.filter((name): name is string => typeof name === "string")
        : [],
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

/** Whether `call` is the step's call: its known arguments exactly, and the awaited ones given. */
function carriesOut(step: OperatorPlanStep, call: ToolCall): boolean {
  if (step.tool === null || step.arguments === null) return false;
  if (toolLookupName(call) !== PLATFORM_PREFIX + step.tool) return false;
  if (step.awaits.length === 0) return canonical(call.args) === canonical(step.arguments);
  const known = step.arguments;
  const allowed = new Set([...Object.keys(known), ...step.awaits]);
  return (
    Object.keys(call.args).every((key) => allowed.has(key)) &&
    step.awaits.every((key) => key in call.args) &&
    Object.keys(known).every((key) => canonical(call.args[key]) === canonical(known[key]))
  );
}

/**
 * Each step of a plan, matched to the call that carried it out.
 *
 * A call matches a step only by evidence (#3959 review): the step's tool and its
 * exact arguments - the match the server makes before the plan stands in for the
 * call - or, for a step whose ids came from an earlier step, its known arguments
 * exactly and the awaited ones given. A call the server recorded under another
 * plan is never this plan's. Nothing is matched by tool name alone, so a step
 * with no such call stays pending; a reuse, which calls nothing, is done.
 *
 * `failed` tells a completed call that answered with a refusal or an unfinished
 * import. `planApprovalId` is the plan's own approval, when the transcript says.
 */
export function planProgress(
  plan: OperatorPlan,
  calls: readonly ToolCall[],
  failed: (call: ToolCall) => boolean,
  planApprovalId: string | null = null,
): PlanStepProgress[] {
  const free = calls.filter(
    (call) =>
      toolLookupName(call).startsWith(PLATFORM_PREFIX) &&
      (call.plan_approval_id == null ||
        planApprovalId === null ||
        call.plan_approval_id === planApprovalId),
  );
  const taken = new Set<string>();
  const matched = new Map<number, ToolCall>();
  const claim = (step: OperatorPlanStep) => {
    const call = free.find((candidate) => !taken.has(candidate.id) && carriesOut(step, candidate));
    if (call === undefined) return;
    taken.add(call.id);
    matched.set(step.number, call);
  };
  // Exact steps first, so a step awaiting an id cannot take another's exact call.
  for (const step of plan.steps) if (step.awaits.length === 0) claim(step);
  for (const step of plan.steps) if (step.awaits.length > 0) claim(step);
  return plan.steps.map((step) => {
    const call = matched.get(step.number) ?? null;
    if (call !== null) return { step, status: callStatus(call, failed), call };
    return { step, status: step.operation === "reuse" ? "completed" : "pending", call: null };
  });
}

export interface TurnPlan {
  call: ToolCall;
  plan: OperatorPlan;
  /** The calls after it, up to the next plan approved in the turn. */
  after: ToolCall[];
}

/**
 * Every plan the turn had approved, each with the calls made under it.
 *
 * Read from each plan call's answer alone: a plan somebody rejected answers with
 * the refusal sentence, its arguments are a plan nobody approved, and it hides
 * neither the plan before it nor its calls (#3959 review).
 */
export function turnPlans(calls: readonly ToolCall[]): TurnPlan[] {
  const approved = calls.flatMap((call, index) => {
    if (toolLookupName(call) !== OPERATOR_PLAN_TOOL || call.status !== "completed") return [];
    const plan = readOperatorPlan(call.result);
    return plan === null ? [] : [{ call, plan, index }];
  });
  return approved.map(({ call, plan, index }, position) => ({
    call,
    plan,
    after: calls.slice(index + 1, approved[position + 1]?.index ?? calls.length),
  }));
}
