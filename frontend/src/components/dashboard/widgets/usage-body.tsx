"use client";

import type { ReactNode } from "react";

import { useUsageStats } from "@/hooks";
import type { WidgetOptions } from "@/lib/dashboard/layouts";
import { EMPTY_CARDS } from "@/lib/dashboard/next-steps";
import type { Period } from "@/lib/dashboard/period";
import type { WidgetId } from "@/lib/dashboard/registry";
import { heldFigures } from "@/lib/query-freshness";
import type { UsageScope, UsageStats } from "@/types/stats";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";

/** Whether nobody ran anything in the window. */
export function ranNothing(usage: UsageStats): boolean {
  return !usage.total_runs;
}

/**
 * The loading/error/empty tree every usage-backed card repeats, once.
 *
 * The narrowing a placement asked for goes into the *read*, never into a filter
 * over the answer, so cards that ask the same question share one request.
 *
 * Empty tells three things apart: nothing ever ran (`first_run_at` is null),
 * nothing in this window, and nothing from the agent or person chosen. A card
 * about money is empty only when nothing was spent either.
 */
export function UsageBody({
  widget,
  period,
  isEmpty = ranNothing,
  options,
  scope,
  children,
}: {
  widget: WidgetId;
  period: Period;
  /** When the card has nothing to draw. No runs, unless it also reads something else. */
  isEmpty?: (usage: UsageStats) => boolean;
  options?: WidgetOptions;
  scope?: UsageScope;
  children: (usage: UsageStats) => ReactNode;
}) {
  const { usage, isLoading, isStale, error, refetch } = useUsageStats(
    { from: period.from, to: period.to },
    {
      scope,
      filter: { agentId: options?.agentId, userId: options?.userId, groupId: options?.groupId },
    },
  );

  if (isLoading) return <WidgetSkeleton shape={EMPTY_CARDS[widget].shape} />;
  if (error) return <WidgetErrorBody onRetry={() => void refetch()} />;
  if (!usage || isEmpty(usage)) {
    return (
      <WidgetEmpty
        widget={widget}
        options={options}
        period={usage?.first_run_at ? period : undefined}
      />
    );
  }
  return <div {...heldFigures(isStale, "flex flex-1 flex-col")}>{children(usage)}</div>;
}

/**
 * The period, when something ran before it: an empty card then says "nothing in
 * these days". Undefined when nothing ever ran, and it says how to begin.
 */
export function useEverRan(period: Period, scope?: UsageScope): Period | undefined {
  const { usage } = useUsageStats({ from: period.from, to: period.to }, { scope });
  return usage?.first_run_at ? period : undefined;
}
