"use client";

import {
  Activity,
  Bot,
  ChartNoAxesCombined,
  CircleCheckBig,
  Coins,
  Gauge,
  Layers2,
  Route,
  Users,
  type LucideIcon,
} from "lucide-react";
import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import { useUsageStats } from "@/hooks";
import type { WidgetOptions } from "@/lib/dashboard/layouts";
import type { Period } from "@/lib/dashboard/period";
import type { UsageStats } from "@/types/stats";
import { cn } from "@/lib/utils";
import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";

const EMPTY_ICON: Record<string, LucideIcon> = {
  summary: ChartNoAxesCombined,
  runs: Activity,
  agents: Bot,
  "model-mix": Layers2,
  surfaces: Route,
  outcomes: CircleCheckBig,
  latency: Gauge,
  "active-users": Users,
  spend: Coins,
};

/** Whether nobody ran anything in the window. */
export function ranNothing(usage: UsageStats): boolean {
  return !usage.total_runs;
}

/**
 * The state handling every composed-response widget shares. All of them ask
 * the same query (deduped by key into one request), and all but the one about
 * money read "zero runs in the window" as their empty state - so the split
 * lives once. `emptyKey` picks the widget's own empty copy: the states are
 * uniform, the words are not.
 */
export function UsageBody({
  period,
  loadingVariant = "chart",
  emptyKey,
  isEmpty = ranNothing,
  options,
  children,
}: {
  period: Period;
  loadingVariant?: "list" | "chart" | "metrics" | "bars";
  emptyKey: string;
  /** When the card has nothing to draw. No runs, unless it also reads something else. */
  isEmpty?: (usage: UsageStats) => boolean;
  /** The card's own narrowing, if it declared any. Rides the query key too. */
  options?: WidgetOptions;
  children: (usage: UsageStats) => ReactNode;
}) {
  const t = useTranslations("dashboard.widgets");
  const { usage, isLoading, isStale, error, refetch } = useUsageStats(
    { from: period.from, to: period.to },
    { filter: { agentId: options?.agentId, userId: options?.userId, groupId: options?.groupId } },
  );

  if (isLoading) return <WidgetSkeleton variant={loadingVariant} />;
  if (error) return <WidgetErrorBody onRetry={() => refetch()} />;
  if (!usage || isEmpty(usage)) {
    return (
      <WidgetEmptyBody
        icon={EMPTY_ICON[emptyKey]}
        title={t(`${emptyKey}.empty.title`)}
        description={t(`${emptyKey}.empty.description`)}
      />
    );
  }
  // Picking a new window holds the old answer rather than blanking ten cards
  // at once, and dims it so the numbers on screen are visibly the ones being
  // replaced. `aria-busy` says the same thing to a screen reader, which cannot
  // see the opacity.
  // Preserve the content minimum so the frame scrolls the whole body, bottom padding included.
  return (
    <div
      aria-busy={isStale || undefined}
      className={cn(
        "flex flex-1 flex-col transition-opacity",
        isStale && "pointer-events-none opacity-50",
      )}
    >
      {children(usage)}
    </div>
  );
}
