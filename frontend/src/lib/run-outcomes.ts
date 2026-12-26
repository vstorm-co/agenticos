/**
 * The completed-share arithmetic shared by the Activity version strip and the
 * dashboard's Outcomes donut.
 *
 * Both surfaces answer one question under one word - what share of a window's
 * runs completed - and the way two screens drift apart on it is the
 * denominator: a donut that reads `cancelled` as "not a failure" and a strip
 * that reads it as "not completed" are each defensible and disagree on the same
 * rows. So the rule this module fixes, and `run-outcomes.test.ts` enforces, is
 * that nothing is excluded: `cancelled` and `budget_exceeded` sit in the
 * denominator like any other outcome, and the two surfaces read one number.
 * `docs/design/activity-plan.md` §8a.4.
 */

import { PROBLEM_STATUSES } from "@/lib/runs/filter-params";
import type { StatusCount, TimeBucket, VersionUsageRow } from "@/types/stats";

/** Runs that completed, over every run in the window with nothing excluded. */
export interface RunTally {
  completed: number;
  total: number;
}

/**
 * The completed share as a fraction in [0, 1], or null for an empty window.
 *
 * Null rather than zero: a share of no runs is unknown, not zero percent, and
 * a caller renders the two differently ("—" versus "0%").
 */
export function completedShare({ completed, total }: RunTally): number | null {
  return total > 0 ? completed / total : null;
}

/**
 * The donut's tally: the clean `completed` count over the sum of every status.
 * `partialRuns` is the window's `partial_runs`, of the runs counted `completed`.
 *
 * Summed here rather than read off `total_runs` so numerator and denominator
 * come from one place and cannot disagree; the backend's own invariant is that
 * the two are equal, since the status counts are the same rows counted twice
 * (`app/schemas/stats.py`).
 */
export function statusTally(
  byStatus: readonly StatusCount[],
  partialRuns?: number | null,
): RunTally {
  let completed = 0;
  let total = 0;
  for (const row of byStatus) {
    total += row.runs;
    if (row.status === "completed") completed += row.runs;
  }
  return { completed: cleanCompletions(completed, partialRuns), total };
}

/**
 * A partial answer is a `completed` run on the wire, and counting it as a clean
 * completion would flatter the window. It keeps its place in the total, so the
 * statuses still sum to the whole, and leaves `completed`.
 */
function cleanCompletions(completed: number, partialRuns: number | null | undefined): number {
  return completed - Math.min(partialRuns ?? 0, completed);
}

/**
 * One version strip row's tally: its clean completions over all of its runs,
 * partial answers taken out of `completed` the way `statusTally` takes them.
 */
export function versionTally(
  row: Pick<VersionUsageRow, "runs" | "completed_runs"> & { partial_runs?: number | null },
): RunTally {
  return { completed: cleanCompletions(row.completed_runs, row.partial_runs), total: row.runs };
}

/**
 * A completed share as a locale-formatted whole-number percent, or a dash for
 * an empty window. Shared so the two surfaces print one string for one number.
 * Rounding never claims a clean sheet or an empty one: ten failures in three
 * thousand runs read 99%, not 100%.
 */
export function formatCompletedShare(share: number | null, locale?: string): string {
  if (share === null) return "—";
  const shown = share > 0 && share < 1 ? Math.min(0.99, Math.max(0.01, share)) : share;
  return new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 0 }).format(
    shown,
  );
}

/** Runs that ended in one of {@link PROBLEM_STATUSES}. */
export function problemCount(byStatus: readonly StatusCount[]): number {
  const problems = new Set<string>(PROBLEM_STATUSES);
  return byStatus.reduce((sum, row) => sum + (problems.has(row.status) ? row.runs : 0), 0);
}

/**
 * Below this many runs a share is read as counts: "0% of 2 runs" says less
 * than "0 finished, 2 failed", and a percentage of a handful moves in steps
 * too large to mean anything.
 */
export const MIN_RUNS_FOR_SHARE = 5;

/**
 * One point per step of a series: its clean completions, partial answers taken
 * out of `completed` the way `statusTally` takes them, so a sparkline climbs and
 * falls with the share printed beside it.
 */
export function completedSeries(
  steps: readonly Pick<TimeBucket, "completed" | "partial">[],
): number[] {
  return steps.map((step) => cleanCompletions(step.completed, step.partial));
}
