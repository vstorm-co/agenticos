"use client";

import { useLocale, useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";

import { useMoney } from "@/components/providers/currency-provider";
import { AnimatedAmount, AnimatedTally } from "@/components/ui";
import { bucketLabeller, timelineOf } from "@/lib/dashboard/timeline";
import {
  completedShare,
  completedSeries,
  formatCompletedShare,
  MIN_RUNS_FOR_SHARE,
  statusTally,
} from "@/lib/run-outcomes";
import { cn } from "@/lib/utils";
import type { TimeBucket, UsageStats } from "@/types/stats";
import { deltaPercent } from "./format";
import { DayBars, type DayBar } from "./primitives/day-bars";

const MEASURES = ["runs", "finished", "spent"] as const;
type Measure = (typeof MEASURES)[number];

/** The timeline as bars, the steps before the very first run drawn as outlines. */
export function useUsageBars(usage: UsageStats) {
  const t = useTranslations("dashboard.usageTabs");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const label = bucketLabeller(usage, locale);
  const steps = timelineOf(usage);
  const step = (usage.timeline?.step_seconds ?? 0) * 1000;
  const first = usage.first_run_at ? new Date(usage.first_run_at).getTime() : null;
  const clean = completedSeries(steps);
  const values: Record<Measure, (bucket: TimeBucket, index: number) => number> = {
    runs: (bucket) => bucket.runs,
    finished: (_bucket, index) => clean[index] ?? 0,
    spent: (bucket) => Number(bucket.cost_usd),
  };
  return (measure: Measure): DayBar[] =>
    steps.map((bucket, index) => {
      const value = values[measure](bucket, index);
      const failed = measure === "runs" ? (bucket.failed ?? 0) : 0;
      const when = label(bucket);
      return {
        key: bucket.start,
        label: when,
        value,
        failed,
        before: first !== null && new Date(bucket.start).getTime() + step <= first,
        said:
          measure === "spent"
            ? `${when}: ${formatMoney(value, locale)}`
            : `${when}: ${t(`said.${measure}`, { count: value })}${
                failed > 0 ? `, ${t("said.failed", { count: failed })}` : ""
              }`,
      };
    });
}

/** Three figures that are the chart's own tabs: how much ran, how much finished, what it cost. */
export function UsageTabs({ usage }: { usage: UsageStats }) {
  const t = useTranslations("dashboard.usageTabs");
  const locale = useLocale();
  const { format: formatMoney } = useMoney();
  const [measure, setMeasure] = useState<Measure>("runs");
  const barsOf = useUsageBars(usage);
  const bars = barsOf(measure);
  const tally = statusTally(usage.by_status ?? [], usage.partial_runs);
  const few = tally.total < MIN_RUNS_FOR_SHARE;
  const filling = bars.some((bar) => bar.before);

  const percent = new Intl.NumberFormat(locale, {
    style: "percent",
    signDisplay: "exceptZero",
    maximumFractionDigits: 0,
  });
  const delta = (current: number, previous: number) => {
    const change = deltaPercent(current, previous);
    return change === null ? null : percent.format(change / 100);
  };
  const failed = (usage.by_status ?? [])
    .filter((row) => row.status === "failed" || row.status === "budget_exceeded")
    .reduce((sum, row) => sum + row.runs, 0);
  const figures: Record<Measure, { value: ReactNode; delta: ReactNode }> = {
    runs: {
      value: <AnimatedTally value={usage.total_runs ?? 0} />,
      delta: delta(usage.total_runs ?? 0, usage.previous_total_runs ?? 0),
    },
    finished: {
      value: few
        ? t("outOf", { count: tally.completed, total: tally.total })
        : formatCompletedShare(completedShare(tally), locale),
      delta:
        failed > 0 ? (
          <span className="text-destructive-ink">{t("said.failed", { count: failed })}</span>
        ) : null,
    },
    spent: {
      value: (
        <AnimatedAmount
          value={usage.cost?.period_usd}
          label={formatMoney(usage.cost?.period_usd, locale)}
        />
      ),
      delta: delta(
        Number(usage.cost?.period_usd ?? 0),
        Number(usage.cost?.previous_period_usd ?? 0),
      ),
    },
  };

  return (
    <div className="flex flex-1 flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div
          role="group"
          aria-label={t("label")}
          className="-mx-2.5 -mt-2 grid min-w-0 grid-cols-3 gap-1 max-sm:w-[calc(100%+1.25rem)]"
        >
          {MEASURES.map((option) => (
            <button
              key={option}
              type="button"
              aria-pressed={measure === option}
              onClick={() => setMeasure(option)}
              className={cn(
                "hover:bg-foreground/[0.04] flex min-w-0 flex-col rounded-xl px-3 py-2 text-start transition-colors max-sm:px-2.5 sm:min-w-40",
                measure === option && "bg-foreground/[0.06]",
              )}
            >
              <span className="text-muted-foreground block text-xs">{t(option)}</span>
              <span className="flex flex-wrap items-baseline gap-x-2 whitespace-nowrap">
                <span className="text-[1.375rem] leading-7 font-semibold tracking-tight">
                  {figures[option].value}
                </span>
                {/* Kept on a phone when empty, so the three tabs are one height. */}
                <span className="text-muted-foreground text-xs max-sm:min-h-4 max-sm:w-full">
                  {figures[option].delta}
                </span>
              </span>
            </button>
          ))}
        </div>
        {filling ? (
          <span className="bg-muted text-muted-foreground rounded-full px-3 py-1 text-xs">
            {t("filling")}
          </span>
        ) : null}
      </div>
      <DayBars
        className="min-h-48 flex-1"
        label={t(measure)}
        bars={bars}
        whole={measure !== "spent"}
        format={(value) =>
          measure === "spent" ? formatMoney(value, locale) : value.toLocaleString(locale)
        }
      />
    </div>
  );
}
