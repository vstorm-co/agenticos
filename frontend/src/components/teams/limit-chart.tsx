"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { dailySpend } from "@/lib/spend-series";
import { cn } from "@/lib/utils";
import type { CostSummary } from "@/types/runs";

/** Room above the tallest thing drawn, so the line can always be pulled higher. */
const HEADROOM = 1.25;

/** A step a hand can hit: a hundred or so of them up the chart, on a round number. */
function roundStep(ceiling: number): number {
  const rough = ceiling / 100;
  const power = 10 ** Math.floor(Math.log10(rough));
  return ([1, 2, 5, 10].find((factor) => factor * power >= rough) as number) * power;
}

/**
 * The last 30 days as they added up, under the limit being set.
 *
 * A number in a box says nothing about whether it is generous or a month's
 * work cut in half. Drawn over what was really spent, the days the agents
 * would have stood still are the faded ones past the line, and dragging the
 * line shows them come and go. The figures are the reporting currency's.
 */
export function LimitChart({
  spend,
  limit,
  disabled,
  onChange,
}: {
  spend: CostSummary;
  /** In the reporting currency; null is no limit. */
  limit: number | null;
  disabled: boolean;
  onChange: (amount: number) => void;
}) {
  const t = useTranslations("teams.limitChart");
  const locale = useLocale();
  const money = useMoney();
  const [now] = useState(() => new Date());
  const day = new Intl.DateTimeFormat(locale, { day: "numeric", month: "long", timeZone: "UTC" });

  const days: { label: string; total: number }[] = [];
  for (const point of dailySpend(spend.by_day, spend.from_date, spend.to_date, now, (at) =>
    day.format(at),
  )) {
    const before = days.at(-1)?.total ?? 0;
    days.push({ label: point.label, total: before + (money.amount(point.value) ?? 0) });
  }
  const spent = days.at(-1)?.total ?? 0;
  // Held from the first drawing: a scale that followed the line would move under the hand.
  const [ceiling, setCeiling] = useState(() => Math.max(spent, limit ?? 0) * HEADROOM);
  if (limit !== null && limit > ceiling) setCeiling(limit * HEADROOM);
  if (ceiling <= 0) return null;

  const step = roundStep(ceiling);
  const line = limit === null ? 1 : limit / ceiling;
  const stopped = limit === null ? [] : days.filter((point) => point.total > limit);
  const said =
    limit === null
      ? t("none")
      : stopped[0]
        ? t("stops", { date: stopped[0].label, count: stopped.length })
        : t("fits");

  return (
    <figure className="mt-5">
      <div className="relative">
        <ul aria-hidden className="flex h-32 items-end gap-1">
          {days.map((point) => (
            <li
              key={point.label}
              data-stopped={limit !== null && point.total > limit ? "" : undefined}
              title={`${point.label}: ${money.formatAmount(point.total, locale)}`}
              style={{ height: `${Math.max(1.5, (point.total / ceiling) * 100)}%` }}
              className={cn(
                "flex-1 rounded-sm transition-colors duration-200",
                limit !== null && point.total > limit ? "bg-foreground/[0.08]" : "bg-foreground/45",
              )}
            />
          ))}
        </ul>
        <span
          aria-hidden
          style={{ bottom: `${line * 100}%` }}
          className={cn(
            "pointer-events-none absolute inset-x-0 border-t-2",
            limit === null ? "border-foreground/30 border-dashed" : "border-foreground",
          )}
        >
          {limit !== null && (
            <span className="bg-foreground text-background absolute end-0 -translate-y-1/2 rounded-full px-2 py-0.5 text-xs font-medium tabular-nums">
              {money.formatAmount(limit, locale, 0)}
            </span>
          )}
        </span>
        {/* The real control, laid over the drawing: half a thumb taller at each end,
            so the line is where the pointer is. */}
        <input
          type="range"
          min={step}
          max={ceiling}
          step={step}
          value={limit ?? ceiling}
          disabled={disabled}
          aria-label={t("slider")}
          aria-valuetext={limit === null ? t("none") : money.formatAmount(limit, locale, 0)}
          onChange={(event) => onChange(Number(event.target.value))}
          className="absolute inset-x-0 -inset-y-2 h-[calc(100%+1rem)] w-full cursor-ns-resize opacity-0 [direction:rtl] [writing-mode:vertical-lr]"
        />
      </div>
      <figcaption aria-live="polite" className="text-muted-foreground mt-3 text-sm">
        {said}
      </figcaption>
    </figure>
  );
}
