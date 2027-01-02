import type { EvalRun } from "@/types/eval-runs";

/** How the newest finished run on a dataset came out, for its card. */
export interface DatasetResult {
  agentId: string;
  /** The candidate's share of cases passed, 0..1. */
  rate: number;
  /** The same agent's last few rates, oldest first, ending with `rate`. */
  trend: number[];
  worse: boolean;
  at: string;
}

const TREND = 5;

function rateOf(run: EvalRun): number | null {
  return run.arms.find((arm) => arm.role === "candidate")?.summary.pass_rate ?? null;
}

/**
 * Each dataset's newest result among runs given newest first.
 *
 * The trend keeps to one agent: two agents measured on the same questions are
 * two lines, and drawing them as one would show a change nobody made.
 */
export function datasetResults(runs: readonly EvalRun[]): Map<string, DatasetResult> {
  const results = new Map<string, DatasetResult>();
  for (const run of runs) {
    const rate = rateOf(run);
    if (run.status !== "completed" || rate === null) continue;
    const known = results.get(run.dataset_id);
    if (known === undefined) {
      results.set(run.dataset_id, {
        agentId: run.agent_id,
        rate,
        trend: [rate],
        worse: run.outcome?.verdict === "worse" || run.outcome?.overall === "worse",
        at: run.ended_at ?? run.created_at,
      });
    } else if (known.agentId === run.agent_id && known.trend.length < TREND) {
      known.trend.unshift(rate);
    }
  }
  return results;
}
