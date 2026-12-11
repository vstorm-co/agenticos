"use client";

import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { useTenantId } from "@/hooks/use-organizations";
import type { HousekeepingSummaryItem, HousekeepingWeek } from "@/lib/housekeeping-api";
import { BarList, type BarListItem } from "../primitives/bar-list";
import { TrendChart } from "../primitives/trend-chart";
import { SEGMENTED_CLASS, segment } from "../segmented";
import { typeHref } from "./housekeeping-links";

/** What both charts plot: how many resources wait, or what reviewing them would save. */
export type Measure = "count" | "amount";

const MEASURES: readonly Measure[] = ["count", "amount"];

function amountOf(value: string | null): number {
  return value === null ? 0 : Number(value);
}

export function MeasureSwitch({
  measure,
  onChange,
}: {
  measure: Measure;
  onChange: (measure: Measure) => void;
}) {
  const t = useTranslations("dashboard.widgets.housekeeping");
  return (
    <div className={SEGMENTED_CLASS} role="group" aria-label={t("measure.label")}>
      {MEASURES.map((option) => (
        <button
          key={option}
          type="button"
          aria-pressed={measure === option}
          className={segment(measure === option)}
          onClick={() => onChange(option)}
        >
          {t(`measure.${option}`)}
        </button>
      ))}
    </div>
  );
}

/** Bars drawn by name; past them the rest fold into one, so the list fits its card. */
const NAMED_TYPES = 4;

/**
 * One bar per type, largest first, each linking to that type's To review
 * filter. Past `NAMED_TYPES` the smallest fold into one Other bar, which links
 * nowhere: Review all lists every suggestion.
 */
export function TypeBars({
  items,
  measure,
}: {
  items: HousekeepingSummaryItem[];
  measure: Measure;
}) {
  const t = useTranslations("dashboard.widgets.housekeeping");
  const locale = useLocale();
  const money = useMoney();
  const orgId = useTenantId();
  const display = (amount: string | null) =>
    measure === "count"
      ? undefined
      : amount === null
        ? t("noAmount")
        : money.format(amount, locale);
  const sorted = [...items].sort(
    (a, b) =>
      (measure === "count" ? b.count - a.count : 0) ||
      amountOf(b.estimated_monthly_usd) - amountOf(a.estimated_monthly_usd),
  );
  const named = sorted.length > NAMED_TYPES + 1 ? sorted.slice(0, NAMED_TYPES) : sorted;
  const rest = sorted.slice(named.length);
  const rows: BarListItem[] = named.map((item) => ({
    label: t(`typeNames.${item.resource_type}`),
    href: typeHref(item.resource_type, orgId),
    value: measure === "count" ? item.count : amountOf(item.estimated_monthly_usd),
    display: display(item.estimated_monthly_usd),
  }));
  if (rest.length > 0) {
    const amounts = rest.flatMap((item) =>
      item.estimated_monthly_usd === null ? [] : [Number(item.estimated_monthly_usd)],
    );
    const restAmount =
      amounts.length > 0 ? String(amounts.reduce((total, value) => total + value, 0)) : null;
    rows.push({
      label: t("otherTypes", { count: rest.length }),
      value:
        measure === "count"
          ? rest.reduce((total, item) => total + item.count, 0)
          : amountOf(restAmount),
      display: display(restAmount),
    });
  }
  return (
    <section className="flex min-w-0 flex-col gap-1">
      <h4 className="text-muted-foreground text-xs font-medium">{t("byType")}</h4>
      <BarList items={rows} />
    </section>
  );
}

/**
 * The last eight weeks as one series. The table beneath is the chart's own
 * reading for a screen reader, which reaches no value inside the SVG.
 */
export function WeeklyTrend({ weeks, measure }: { weeks: HousekeepingWeek[]; measure: Measure }) {
  const t = useTranslations("dashboard.widgets.housekeeping");
  const locale = useLocale();
  const money = useMoney();
  const day = new Intl.DateTimeFormat(locale, { month: "short", day: "numeric", timeZone: "UTC" });
  const points = weeks.map((week) => ({
    label: day.format(new Date(`${week.week_start}T12:00:00Z`)),
    value: measure === "count" ? week.count : amountOf(week.estimated_monthly_usd),
  }));
  const caption = t(measure === "count" ? "trendCaption" : "trendCaptionAmount");
  return (
    <section className="flex min-w-0 flex-col gap-1">
      <h4 className="text-muted-foreground text-xs font-medium">{t("trend")}</h4>
      <TrendChart
        data={points}
        money={measure === "amount"}
        seriesName={t(`measure.${measure}`)}
        everyLabel
        className="h-36 @2xl/widget:h-auto @2xl/widget:min-h-28 @2xl/widget:flex-1"
      />
      <table className="sr-only">
        <caption>{caption}</caption>
        <tbody>
          {points.map((point) => (
            <tr key={point.label}>
              <th scope="row">{point.label}</th>
              <td>
                {measure === "count"
                  ? point.value.toLocaleString(locale)
                  : money.format(String(point.value), locale)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p aria-hidden className="text-muted-foreground text-xs">
        {caption}
      </p>
    </section>
  );
}
