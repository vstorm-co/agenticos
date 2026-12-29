"use client";

import type { ReactNode } from "react";

import { useUsageStats } from "@/hooks";
import type { WidgetOptions } from "@/lib/dashboard/layouts";
import { EMPTY_CARDS } from "@/lib/dashboard/next-steps";
import type { Period } from "@/lib/dashboard/period";
import type { WidgetId } from "@/lib/dashboard/registry";
import type { UsageScope, UsageStats } from "@/types/stats";
import { cn } from "@/lib/utils";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";

/**
 * The loading/error/empty tree every usage-backed card repeats, once.
 *
 * The narrowing a placement asked for goes into the *read*, never into a filter
 * over the answer, so cards that ask the same question share one request.
 *
 * Empty tells three things apart: nothing ever ran (`first_run_at` is null),
 * nothing in this window, and nothing from the agent or person chosen.
 */
export function UsageBody({
  widget,
  period,
  options,
  scope,
  children,
}: {
  widget: WidgetId;
  period: Period;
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
  if (!usage?.total_runs) {
    return (
      <WidgetEmpty
        widget={widget}
        options={options}
        period={usage?.first_run_at ? period : undefined}
      />
    );
  }
  return (
    <div
      aria-busy={isStale || undefined}
      className={cn(
        "flex flex-1 flex-col transition-opacity",
        // Recede, do not vanish: the numbers a reader was looking at stay put
        // and visibly stop being current until the new window's arrive.
        isStale && "pointer-events-none opacity-50",
      )}
    >
      {children(usage)}
    </div>
  );
}

/**
 * The period, when something ran before it: an empty card then says "nothing in
 * these days". Undefined when nothing ever ran, and it says how to begin.
 */
export function useEverRan(period: Period, scope?: UsageScope): Period | undefined {
  const { usage } = useUsageStats({ from: period.from, to: period.to }, { scope });
  return usage?.first_run_at ? period : undefined;
}
