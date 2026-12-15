"use client";

import type { ReactNode } from "react";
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

/** Bars the widget draws by name; past them the rest fold into one, so the list fits its card. */
const NAMED_TYPES = 4;

/** The key `TypeBars` hands `onSelect` for the folded bar. */
export const OTHER_TYPES = "other";

/** The bars drawn by name, largest first, and the smallest types folded into Other. */
export interface TypeFold {
  named: HousekeepingSummaryItem[];
  rest: HousekeepingSummaryItem[];
}

/**
 * The widget's rule for which types get a bar of their own: sorted by the measure, then
 * by saving, keeping the order it was handed among equals; past `named` of them the
 * rest fold into one Other bar, unless only one would fold, which is then drawn by name.
 */
export function foldTypes(
  items: readonly HousekeepingSummaryItem[],
  measure: Measure,
  named: number = NAMED_TYPES,
): TypeFold {
  const sorted = [...items].sort(
    (a, b) =>
      (measure === "count" ? b.count - a.count : 0) ||
      amountOf(b.estimated_monthly_usd) - amountOf(a.estimated_monthly_usd),
  );
  const shown = sorted.length > named + 1 ? sorted.slice(0, named) : sorted;
  return { named: shown, rest: sorted.slice(shown.length) };
}

/**
 * One bar per type, largest first, each linking to that type's To review
 * filter. Past `named` types the smallest fold into one Other bar, which links
 * nowhere: Review all lists every suggestion.
 *
 * With `onSelect` the bars are a filter instead: each is a toggle button, Other
 * included, `selected` names the one that is on, and the label carries the count.
 */
export function TypeBars({
  items,
  measure,
  named = NAMED_TYPES,
  selected = null,
  onSelect,
  labelOf,
  iconOf,
  heading = true,
}: {
  items: HousekeepingSummaryItem[];
  measure: Measure;
  named?: number;
  selected?: string | null;
  onSelect?: (key: string) => void;
  /** A type's name, when the caller names types otherwise than the widget does. */
  labelOf?: (item: HousekeepingSummaryItem) => string;
  iconOf?: (item: HousekeepingSummaryItem) => ReactNode;
  heading?: boolean;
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
  const nameOf =
    labelOf ?? ((item: HousekeepingSummaryItem) => t(`typeNames.${item.resource_type}`));
  const label = (name: string, count: number) =>
    onSelect && measure === "amount" ? t("typeWithCount", { type: name, count }) : name;
  const fold = foldTypes(items, measure, named);
  const rows: BarListItem[] = fold.named.map((item) => ({
    label: label(nameOf(item), item.count),
    value: measure === "count" ? item.count : amountOf(item.estimated_monthly_usd),
    display: display(item.estimated_monthly_usd),
    icon: iconOf?.(item),
    ...(onSelect
      ? {
          onSelect: () => onSelect(item.resource_type),
          pressed: selected === item.resource_type,
        }
      : { href: typeHref(item.resource_type, orgId) }),
  }));
  if (fold.rest.length > 0) {
    const amounts = fold.rest.flatMap((item) =>
      item.estimated_monthly_usd === null ? [] : [Number(item.estimated_monthly_usd)],
    );
    const restAmount =
      amounts.length > 0 ? String(amounts.reduce((total, value) => total + value, 0)) : null;
    const restCount = fold.rest.reduce((total, item) => total + item.count, 0);
    rows.push({
      label: onSelect
        ? label(t("otherBar"), restCount)
        : t("otherTypes", { count: fold.rest.length }),
      value: measure === "count" ? restCount : amountOf(restAmount),
      display: display(restAmount),
      ...(onSelect && {
        onSelect: () => onSelect(OTHER_TYPES),
        pressed: selected === OTHER_TYPES,
        detail: fold.rest.map(nameOf).join(", "),
      }),
    });
  }
  const bars = (
    <BarList
      items={rows}
      {...(onSelect && {
        markClassName: measure === "count" ? "bg-[var(--series-1)]" : "bg-[var(--series-2)]",
      })}
    />
  );
  if (!heading) return bars;
  return (
    <section className="flex min-w-0 flex-col gap-1">
      <h4 className="text-muted-foreground text-xs font-medium">{t("byType")}</h4>
      {bars}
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
