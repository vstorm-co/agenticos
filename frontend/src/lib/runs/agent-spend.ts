import { subtractUsd } from "@/lib/money";
import type { CostByAgent } from "@/types/runs";

/** One agent's line on the Spend tab: its own runs, with platform work beside them. */
export interface AgentSpend extends CostByAgent {
  /** What the agent's own runs cost. Null for an amount that could not be read. */
  ownCost: string | null;
  ownRuns: number;
  /** How many of those runs had no price, which makes `ownCost` a floor. */
  ownUnpriced: number;
  /** Null where the answer does not say: an older server's, or one saved on the device. */
  platformCost: string | null;
  platformUnpriced: number;
}

/**
 * Takes platform work out of each agent's own figures, the dearest agent first.
 *
 * The server counts it inside `cost_usd`, so that the rows add up to the bill. Shown
 * whole beside a column of its own, every platform dollar would be there twice.
 */
export function agentSpend(rows: readonly CostByAgent[]): AgentSpend[] {
  return rows
    .map((row) => {
      const {
        background_usd: platformCost = null,
        background_run_count: platformRuns = 0,
        background_partial_run_count: platformUnpriced = 0,
      } = row;
      return {
        ...row,
        ownCost: subtractUsd(row.cost_usd, platformCost ?? "0"),
        ownRuns: row.run_count - platformRuns,
        ownUnpriced: row.partial_run_count - platformUnpriced,
        platformCost,
        platformUnpriced,
      };
    })
    .sort((left, right) => Number(right.ownCost) - Number(left.ownCost));
}
