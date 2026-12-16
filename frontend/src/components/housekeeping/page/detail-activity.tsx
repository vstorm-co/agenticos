"use client";

import { useLocale, useTranslations } from "next-intl";

import { useMoney } from "@/components/providers/currency-provider";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type {
  ActivityMarker,
  HousekeepingActivity,
  HousekeepingItem,
  HousekeepingTimelineEvent,
  MonthCost,
} from "@/lib/housekeeping-api";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores/auth-store";
import {
  chartModel,
  type Column,
  type EventLabel,
  eventLabels,
  LABEL_SPAN,
  type SeriesTotal,
  type Tone,
  zoneOf,
} from "./detail-chart";

const TONE_BG: Record<Tone, string> = {
  teal: "bg-[var(--series-2)]",
  indigo: "bg-[var(--series-1)]",
};

/** Dates the chart and the timeline print, short: "Nov 23". */
function useShortDate() {
  const locale = useLocale();
  const format = new Intl.DateTimeFormat(locale, { month: "short", day: "numeric" });
  return (iso: string) => format.format(new Date(iso.length === 10 ? `${iso}T00:00:00` : iso));
}

/** What a marker says happened: "Switched to Opus · Nov 23", "Last used Nov 23". */
function useEventText() {
  const t = useTranslations("housekeeping.detail.activity");
  const day = useShortDate();
  return (marker: ActivityMarker) =>
    marker.kind === "last_used"
      ? t("lastUsedOn", { date: day(marker.at) })
      : t("modelChange", { model: marker.model_label ?? "none", date: day(marker.at) });
}

/** A section's heading, with what it covers beside it. */
export function SectionTitle({
  children,
  aside,
}: {
  children: React.ReactNode;
  aside?: React.ReactNode;
}) {
  return (
    <div className="mb-3 flex items-baseline gap-2">
      <h3 className="text-sm font-semibold">{children}</h3>
      <span className="flex-1" />
      {aside}
    </div>
  );
}

/**
 * What the resource did in each of the last 13 weeks, or, for a type with no
 * per-day records, the dates that are known about it. A week the platform no longer
 * holds is drawn as not kept, never as zero.
 */
export function DetailActivity({
  item,
  flaggedModel,
}: {
  item: HousekeepingItem;
  flaggedModel: string | null;
}) {
  const t = useTranslations("housekeeping.detail.activity");
  if (item.activity === null) return <Timeline item={item} />;
  return (
    <section aria-labelledby="hk-detail-activity">
      <SectionTitle aside={<span className="text-muted-foreground text-xs">{t("window")}</span>}>
        <span id="hk-detail-activity">{t("title")}</span>
      </SectionTitle>
      <Chart item={item} activity={item.activity} flaggedModel={flaggedModel} />
    </section>
  );
}

/** Reasons judged on the last 30 days of activity, as their own sentences say. */
const MONTH_REASONS = new Set([
  "fires_more_than_read",
  "same_answer",
  "synced_more_than_searched",
  "syncs_change_nothing",
  "expensive_model",
]);

/** How many days the suggestion was judged on, when that is shorter than the chart. */
function judgedOnDays(item: HousekeepingItem): number | null {
  for (const finding of item.suggestions) {
    const days = finding.params.days;
    if (finding.reason_key === "schedule_unchanged" && typeof days === "number") return days;
    if (MONTH_REASONS.has(finding.reason_key)) return 30;
  }
  return null;
}

function Chart({
  item,
  activity,
  flaggedModel,
}: {
  item: HousekeepingItem;
  activity: HousekeepingActivity;
  flaggedModel: string | null;
}) {
  const t = useTranslations("housekeeping.detail.activity");
  const day = useShortDate();
  const zone = zoneOf(useAuthStore((state) => state.user?.time_zone));
  const model = chartModel(item.resource_type, activity, zone);
  const label = (total: Pick<SeriesTotal, "measure">) =>
    total.measure === "flagged"
      ? t("flagged", { model: flaggedModel ?? "none" })
      : t(`measure.${total.measure}`);
  const event = useEventText();
  // The Last used figure below already gives that date.
  const tiled = item.usage !== null && item.usage.last_used_at !== null;
  const before = model.markers.filter(
    (placed) => placed.column === null && !(tiled && placed.marker.kind === "last_used"),
  );
  const labels = eventLabels(model.markers, model.columns.length);
  const gap = activity.gap_reason;
  const judgedOn = judgedOnDays(item);
  return (
    <div className="space-y-3">
      <ul className="text-muted-foreground flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {model.totals.map((total) => (
          <li key={total.measure} className="flex items-center gap-1.5">
            <span aria-hidden className={cn("size-2 rounded-sm", TONE_BG[total.tone])} />
            {label(total)}
          </li>
        ))}
      </ul>
      <div className="flex gap-2">
        <div
          aria-hidden
          className="text-muted-foreground flex h-36 flex-col-reverse justify-between self-end font-mono text-[10px] tabular-nums"
        >
          {model.ticks.map((tick) => (
            <span key={tick}>{tick}</span>
          ))}
        </div>
        <div className="min-w-0 flex-1">
          {labels.length > 0 && (
            <EventLabels labels={labels} columns={model.columns.length} text={event} />
          )}
          <div className="relative h-36">
            <div aria-hidden className="absolute inset-0 flex flex-col justify-between">
              {model.ticks.map((tick) => (
                <span key={tick} className="border-foreground/[0.06] border-t" />
              ))}
            </div>
            <ol className="absolute inset-0 flex items-end gap-1" aria-label={t("chart")}>
              {model.columns.map((column, index) => (
                <WeekColumn
                  key={column.weekStart}
                  column={column}
                  form={model.form}
                  label={label}
                  markers={model.markers.filter((placed) => placed.column === index)}
                />
              ))}
            </ol>
            {model.empty && (
              <p className="text-muted-foreground absolute inset-x-0 top-1/2 -translate-y-1/2 text-center text-xs">
                {t(`empty.${item.resource_type}`)}
              </p>
            )}
          </div>
        </div>
      </div>
      <div className="text-muted-foreground flex justify-between pl-6 font-mono text-[10px]">
        {model.columns
          .filter((_, index) => index % 4 === 0)
          .map((column) => (
            <span key={column.weekStart}>{day(column.weekStart)}</span>
          ))}
      </div>
      {(gap !== null || before.length > 0) && (
        <p className="text-muted-foreground flex flex-wrap gap-x-3 text-xs">
          {gap !== null && <span>{t(`gap.${gap}`, { date: day(activity.series_start) })}</span>}
          {before.map(({ marker }) => (
            <span key={`${marker.kind}-${marker.at}`} className="text-[var(--series-3)]">
              <span aria-hidden>← </span>
              {event(marker)}
            </span>
          ))}
        </p>
      )}
      {judgedOn !== null && (
        <p className="text-muted-foreground text-xs">{t("judgedOn", { days: judgedOn })}</p>
      )}
      <Figures item={item} activity={activity} totals={model.totals} label={label} />
      <MonthlyCosts item={item} />
    </div>
  );
}

function WeekColumn({
  column,
  form,
  label,
  markers,
}: {
  column: Column;
  form: "stacked" | "paired" | "single";
  label: (total: Pick<SeriesTotal, "measure">) => string;
  markers: ReturnType<typeof chartModel>["markers"];
}) {
  const t = useTranslations("housekeeping.detail.activity");
  const locale = useLocale();
  const money = useMoney();
  const day = useShortDate();
  const event = useEventText();
  const parts = column.kept
    ? column.segments.map((segment) => `${label(segment)}: ${segment.value}`)
    : [t("notKept")];
  const spent =
    column.costUsd !== null ? t("spent", { amount: money.format(column.costUsd, locale) }) : null;
  const summary = [t("week", { date: day(column.weekStart) }), ...parts, spent]
    .filter(Boolean)
    .join(", ");
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <li
          aria-label={summary}
          data-kept={column.kept}
          className={cn(
            "relative flex h-full min-w-0 flex-1 items-end justify-center",
            form === "stacked" && "flex-col-reverse items-stretch justify-start",
            form === "paired" && "gap-px",
            column.current && "opacity-55",
          )}
        >
          {column.kept ? (
            column.segments.map((segment) => (
              <span
                key={segment.measure}
                data-measure={segment.measure}
                className={cn(
                  TONE_BG[segment.tone],
                  form === "stacked" ? "w-full" : "w-full max-w-3",
                  "rounded-t-[2px]",
                  segment.value === 0 && "opacity-30",
                )}
                style={{
                  height: segment.value === 0 ? "1.5px" : `${segment.share * 100}%`,
                }}
              />
            ))
          ) : (
            <span
              data-testid="not-kept"
              className="h-full w-full rounded-sm bg-[repeating-linear-gradient(135deg,oklch(from_var(--color-foreground)_l_c_h/0.08)_0_3px,transparent_3px_6px)]"
            />
          )}
          {markers.map(({ marker }) => (
            <span
              key={`${marker.kind}-${marker.at}`}
              aria-hidden
              className="absolute inset-y-0 right-0 border-r border-dashed border-[var(--series-3)]"
            />
          ))}
        </li>
      </TooltipTrigger>
      <TooltipContent className="flex flex-col gap-0.5 text-xs">
        <span className="font-medium">{t("week", { date: day(column.weekStart) })}</span>
        {parts.map((part) => (
          <span key={part}>{part}</span>
        ))}
        {spent !== null && <span className="text-[var(--series-2)]">{spent}</span>}
        {markers.map(({ marker }) => (
          <span key={`${marker.kind}-${marker.at}`} className="text-[var(--series-3)]">
            {event(marker)}
          </span>
        ))}
      </TooltipContent>
    </Tooltip>
  );
}

/** Where a marker's line sits across the chart, gaps between the weeks included. */
function lineAt(column: number, columns: number): string {
  const after = columns - 1 - column;
  return `calc(${(after / columns) * 100}% + ${(after * 4) / columns}px)`;
}

/** The row above the chart naming what each marker's line stands for. */
function EventLabels({
  labels,
  columns,
  text,
}: {
  labels: EventLabel[];
  columns: number;
  text: (marker: ActivityMarker) => string;
}) {
  const t = useTranslations("housekeeping.detail.activity");
  return (
    <div className="relative h-5" data-testid="event-labels">
      {labels.map((label) => {
        const lines = label.markers.map(text);
        const at = lineAt(label.column, columns);
        return (
          <Tooltip key={`${label.column}-${label.side}`}>
            <TooltipTrigger asChild>
              <button
                type="button"
                aria-label={
                  lines.length === 1
                    ? lines[0]
                    : `${t("eventCount", { count: lines.length })}: ${lines.join("; ")}`
                }
                className={cn(
                  "focus-visible:ring-ring absolute top-0 truncate rounded-sm px-1 text-[10px] leading-5 text-[var(--series-3)] focus-visible:ring-2 focus-visible:outline-none",
                  label.side === "before" ? "text-right" : "text-left",
                )}
                style={{
                  maxWidth: `${(LABEL_SPAN / columns) * 100}%`,
                  ...(label.side === "before" ? { right: at } : { left: `calc(100% - ${at})` }),
                }}
              >
                {lines.length === 1 ? lines[0] : t("eventCount", { count: lines.length })}
              </button>
            </TooltipTrigger>
            <TooltipContent className="flex flex-col gap-0.5 text-xs">
              {lines.map((line, index) => (
                <span key={`${index}-${line}`}>{line}</span>
              ))}
            </TooltipContent>
          </Tooltip>
        );
      })}
    </div>
  );
}

/** The 90-day totals, the counts only some types record, and the last use. */
function Figures({
  item,
  activity,
  totals,
  label,
}: {
  item: HousekeepingItem;
  activity: HousekeepingActivity;
  totals: SeriesTotal[];
  label: (total: Pick<SeriesTotal, "measure">) => string;
}) {
  const t = useTranslations("housekeeping.detail.activity");
  const day = useShortDate();
  const extra = (["failed", "callers", "people", "agents"] as const).flatMap((key) =>
    activity.figures[key] === null ? [] : [{ key, value: activity.figures[key] }],
  );
  return (
    <dl className="grid grid-cols-[repeat(auto-fit,minmax(7.5rem,1fr))] gap-2">
      {totals.map((total) => (
        <Figure key={total.measure} label={label(total)}>
          {total.total}
        </Figure>
      ))}
      {extra.map(({ key, value }) => (
        <Figure key={key} label={t(`figures.${key}`)}>
          {value}
        </Figure>
      ))}
      {item.usage !== null && (
        <Figure label={t("figures.lastUsed")}>
          <span className="text-[var(--series-3)]">
            {item.usage.last_used_at === null ? t("figures.notUsed") : day(item.usage.last_used_at)}
          </span>
        </Figure>
      )}
    </dl>
  );
}

function Figure({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="bg-muted/40 rounded-lg border px-3 py-2">
      <dt className="text-muted-foreground text-xs">{label}</dt>
      <dd className="text-base font-semibold tabular-nums">{children}</dd>
    </div>
  );
}

/** What it spent in each of the last three months and this one so far; only with money. */
function MonthlyCosts({ item }: { item: HousekeepingItem }) {
  const t = useTranslations("housekeeping.detail.months");
  const locale = useLocale();
  const money = useMoney();
  const months = item.monthly_costs;
  if (months === null) return null;
  const top = Math.max(...months.map((month) => Number(month.cost_usd ?? 0)), 0);
  const saving = item.suggestions.reduce(
    (best, finding) => Math.max(best, Number(finding.estimated_monthly_usd ?? 0)),
    0,
  );
  return (
    <section aria-labelledby="hk-detail-months" className="pt-2">
      <SectionTitle>
        <span id="hk-detail-months">{t("title")}</span>
      </SectionTitle>
      <ul className="grid grid-cols-4 gap-3">
        {months.map((month) => (
          <Month key={month.month} month={month} top={top} />
        ))}
      </ul>
      {saving > 0 && item.monthly_cost_usd !== null && (
        <p className="text-muted-foreground mt-3 text-xs">
          {t.rich("compare", {
            saving: money.format(String(saving), locale),
            cost: money.format(item.monthly_cost_usd, locale),
            b: (chunks) => <span className="font-semibold text-[var(--series-2)]">{chunks}</span>,
          })}
        </p>
      )}
    </section>
  );
}

function Month({ month, top }: { month: MonthCost; top: number }) {
  const t = useTranslations("housekeeping.detail.months");
  const locale = useLocale();
  const money = useMoney();
  const name = new Intl.DateTimeFormat(locale, { month: "short" }).format(
    new Date(`${month.month}T00:00:00`),
  );
  const value = Number(month.cost_usd ?? 0);
  return (
    <li className="min-w-0">
      <span className="text-muted-foreground block truncate text-xs">
        {month.partial ? t("soFar", { month: name }) : name}
      </span>
      <span className="block text-sm font-semibold tabular-nums">
        {month.cost_usd === null ? t("incomplete") : money.format(month.cost_usd, locale)}
      </span>
      <span className="bg-muted mt-1 block h-1.5 overflow-hidden rounded-full">
        <span
          className="block h-full rounded-full bg-[var(--series-2)]"
          style={{ width: `${top === 0 ? 0 : (value / top) * 100}%` }}
        />
      </span>
    </li>
  );
}

/** The dated facts about a resource with no per-day records, newest first. */
function Timeline({ item }: { item: HousekeepingItem }) {
  const t = useTranslations("housekeeping.detail.timeline");
  const locale = useLocale();
  const format = new Intl.DateTimeFormat(locale, { dateStyle: "medium" });
  const events = [...item.timeline].reverse();
  return (
    <section aria-labelledby="hk-detail-timeline">
      <SectionTitle>
        <span id="hk-detail-timeline">{t("title")}</span>
      </SectionTitle>
      <p className="text-muted-foreground mb-3 text-xs">{t(`lead.${item.resource_type}`)}</p>
      <ol className="border-border ml-1 space-y-3 border-l pl-4">
        {events.map((event) => (
          <TimelineEvent key={`${event.kind}-${event.at}`} event={event} format={format} />
        ))}
        {!item.timeline.some((event) => event.kind === "last_used") && (
          <li className="text-muted-foreground relative text-sm">
            <span
              aria-hidden
              className="absolute top-1.5 -left-[21px] size-2 rounded-full border border-dashed border-current"
            />
            {t("neverUsed")}
          </li>
        )}
      </ol>
    </section>
  );
}

function TimelineEvent({
  event,
  format,
}: {
  event: HousekeepingTimelineEvent;
  format: Intl.DateTimeFormat;
}) {
  const t = useTranslations("housekeeping.detail.timeline");
  const future = new Date(event.at).getTime() > new Date().getTime();
  return (
    <li className="relative text-sm">
      <span
        aria-hidden
        className={cn(
          "absolute top-1.5 -left-[21px] size-2 rounded-full",
          future ? "bg-[var(--series-3)]" : "bg-muted-foreground/60",
        )}
      />
      <span className="font-medium">{t(`kind.${event.kind}`)}</span>
      <span className="text-muted-foreground ml-2 text-xs">
        {format.format(new Date(event.at))}
      </span>
    </li>
  );
}
