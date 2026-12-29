"use client";

import { useLocale, useTranslations } from "next-intl";

import { PeriodControl } from "@/components/dashboard/period-control";
import { useMoney } from "@/components/providers/currency-provider";
import { WidgetErrorBody } from "@/components/dashboard/widget-states";
import { AnimatedAmount, AnimatedTally, Skeleton, StepBars } from "@/components/ui";
import { useUsageStats } from "@/hooks/use-usage-stats";
import type { Period } from "@/lib/dashboard/period";
import { bucketLabeller, timelineOf } from "@/lib/dashboard/timeline";
import { completedShare, statusTally } from "@/lib/run-outcomes";

/** The person's own period: how much ran, how much of it finished, what it cost, and when. */
export function PeriodFigures({
  period,
  onPeriodChange,
}: {
  period: Period;
  onPeriodChange: (period: Period) => void;
}) {
  const t = useTranslations("dashboard.widgets.my-summary");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const { usage, isLoading, error, refetch } = useUsageStats(
    { from: period.from, to: period.to },
    { scope: "own" },
  );
  const rate = completedShare(statusTally(usage?.by_status ?? [], usage?.partial_runs));
  const figures = [
    { label: t("runs"), value: <AnimatedTally value={usage?.total_runs ?? 0} /> },
    {
      label: t("finished"),
      value: rate === null ? "—" : new Intl.NumberFormat(locale, { style: "percent" }).format(rate),
    },
    {
      label: t("spent"),
      value: (
        <AnimatedAmount
          value={usage?.cost?.period_usd}
          label={t("spentLabel", { amount: formatMoney(usage?.cost?.period_usd, locale) })}
        />
      ),
    },
  ];
  return (
    <section aria-label={t("title")} className="bg-card rounded-2xl border p-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <dl className="grid grid-cols-3 gap-6 sm:flex sm:gap-12">
          {figures.map((figure) => (
            <div key={figure.label}>
              <dt className="text-muted-foreground text-sm">{figure.label}</dt>
              <dd className="mt-1 text-2xl font-semibold tracking-tight tabular-nums sm:text-3xl">
                {isLoading ? <Skeleton className="h-8 w-16" /> : error ? "—" : figure.value}
              </dd>
            </div>
          ))}
        </dl>
        <div data-tour="dashboard-filters" className="max-md:hidden">
          <PeriodControl period={period} onChange={onPeriodChange} variant="menu" />
        </div>
      </div>
      {error ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : (
        <RunBars usage={usage} loading={isLoading} />
      )}
    </section>
  );
}

/** One bar for each step of the period, the latest in ink; each names its own day and count. */
function RunBars({
  usage,
  loading,
}: {
  usage: ReturnType<typeof useUsageStats>["usage"];
  loading: boolean;
}) {
  const t = useTranslations("dashboard.myDay");
  const locale = useLocale();
  const buckets = timelineOf(usage);
  const label = bucketLabeller(usage, locale);
  if (loading) return <Skeleton className="mt-6 h-24 w-full" />;
  return (
    <StepBars
      className="mt-6"
      label={t("runsByDay")}
      bars={buckets.map((bucket) => ({
        key: bucket.start,
        value: bucket.runs,
        said: `${label(bucket)}: ${t("runs", { count: bucket.runs })}`,
      }))}
    />
  );
}
