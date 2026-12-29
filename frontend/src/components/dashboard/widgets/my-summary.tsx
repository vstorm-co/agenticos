"use client";

import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { AnimatedAmount, AnimatedTally, Figure, StepBars } from "@/components/ui";
import { useUsageStats } from "@/hooks/use-usage-stats";
import { bucketLabeller, timelineOf } from "@/lib/dashboard/timeline";

import { FinishedFigure } from "../finished-figure";
import { WidgetFrame } from "../widget-frame";
import { WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** The person's own period: how much ran, how much of it finished, what it cost, and when. */
export function MySummaryWidget({ title, hint, period, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.my-summary");
  const tDay = useTranslations("dashboard.myDay");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const { usage, isLoading, error, refetch } = useUsageStats(
    { from: period.from, to: period.to },
    { scope: "own" },
  );
  const label = bucketLabeller(usage, locale);
  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      {error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : isLoading ? (
        <WidgetSkeleton variant="metrics" columns={3} />
      ) : (
        <>
          <div className="grid grid-cols-3 gap-4 @min-[36rem]/widget:gap-6">
            <Figure label={t("runs")} value={<AnimatedTally value={usage?.total_runs ?? 0} />} />
            <FinishedFigure
              label={t("finished")}
              byStatus={usage?.by_status ?? []}
              partialRuns={usage?.partial_runs}
              period={period}
            />
            <Figure
              label={t("spent")}
              value={
                <AnimatedAmount
                  value={usage?.cost?.period_usd}
                  label={t("spentLabel", { amount: formatMoney(usage?.cost?.period_usd, locale) })}
                />
              }
            />
          </div>
          <StepBars
            className="mt-5 min-h-24 lg:h-auto lg:flex-1"
            label={tDay("runsByDay")}
            bars={timelineOf(usage).map((bucket) => ({
              key: bucket.start,
              value: bucket.runs,
              said: `${label(bucket)}: ${tDay("runs", { count: bucket.runs })}`,
            }))}
          />
        </>
      )}
    </WidgetFrame>
  );
}
