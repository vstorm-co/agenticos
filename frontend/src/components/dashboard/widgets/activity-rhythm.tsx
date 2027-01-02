"use client";

import { useTranslations } from "next-intl";

import { useUsageByHour, useUsageStats } from "@/hooks";
import { cardRunsHref } from "@/lib/runs/filter-params";
import { Heatmap } from "../primitives/heatmap";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** Every sixth hour, so the axis reads without the labels colliding. */
const HOUR_TICKS = [0, 6, 12, 18];

/** The days as rows, Monday first; the API counts them from Sunday. */
const WEEK = [1, 2, 3, 4, 5, 6, 0];

/** Below this many runs the darkest cell is one afternoon, not a habit. */
const RUNS_FOR_A_PATTERN = 20;

/**
 * When the organization actually works - a week by an hour, shaded by runs.
 *
 * The trend card answers how much and the outcomes card answers how well; this
 * answers *when*, which is the question behind "why did that batch time out at
 * nine on a Monday" and behind whether a maintenance window is a quiet one.
 *
 * Its own request, because a hundred and sixty-eight cells do not belong in
 * every dashboard load and only this card asks.
 *
 * The grid is UTC, like every other bucket the stats endpoint answers. An
 * organization spread across timezones reads its own rhythm shifted, which is
 * the honest answer until a run records the zone it arrived from - the card's
 * axis says UTC rather than leaving a reader to assume it is theirs.
 */
export function ActivityRhythmWidget({ title, period, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.activity-rhythm");
  const { byHour, isLoading, isStale, error, refetch } = useUsageByHour(
    { from: period.from, to: period.to },
    { filter: { agentId: options?.agentId, userId: options?.userId, groupId: options?.groupId } },
  );

  // Already in the cache for the cards beside this one: it says whether an empty
  // week means nothing ever ran, or nothing in this window.
  const { usage } = useUsageStats(
    { from: period.from, to: period.to },
    { filter: { agentId: options?.agentId, userId: options?.userId, groupId: options?.groupId } },
  );
  const runs = byHour.reduce((sum, cell) => sum + cell.runs, 0);

  return (
    <WidgetFrame
      title={title}
      suffix={
        runs > 0 && runs < RUNS_FOR_A_PATTERN ? t("few", { count: RUNS_FOR_A_PATTERN }) : null
      }
      seeAll={cardRunsHref({ period, card: options })}
      options={options}
      isStale={isStale}
    >
      {isLoading ? (
        <WidgetSkeleton shape="heat" />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : byHour.length === 0 ? (
        <WidgetEmpty
          widget="activity-rhythm"
          options={options}
          period={usage?.first_run_at ? period : undefined}
        />
      ) : (
        // One grid holds the labels, the cells and the axis, so a day name sits
        // on the row it names and an hour tick under the column it names -
        // rather than three boxes lined up by a `pl-8` that was right at one
        // card width. `min-h-40` is the floor a week of rectangles needs to
        // still be readable; above it the cells take whatever the card has.
        <div
          className="grid min-h-40 flex-1 gap-x-2.5 gap-y-2"
          style={{
            // i18n-exempt: CSS grid templates, not words on screen
            gridTemplateColumns: "auto minmax(0, 1fr)",
            gridTemplateRows: "minmax(0, 1fr) auto",
          }}
        >
          {/* The day names. `weekday` is Postgres' `dow`, so index 0 is Sunday
              and the catalog is keyed the same way - the mapping stays in one
              place rather than being undone here and redone in a translation. */}
          <div
            className="text-muted-foreground grid text-xs leading-none"
            // i18n-exempt: a CSS grid template, not words on screen
            style={{ gridTemplateRows: "repeat(7, minmax(0, 1fr))" }}
          >
            {WEEK.map((day) => (
              <span key={day} className="flex items-center">
                {t(`weekdays.${day}`)}
              </span>
            ))}
          </div>
          <Heatmap
            rows={7}
            columns={24}
            cells={byHour.map((cell) => ({
              row: WEEK.indexOf(cell.weekday),
              column: cell.hour,
              value: cell.runs,
              caption: t("cell", {
                day: t(`weekdays.${cell.weekday}`),
                hour: cell.hour,
                count: cell.runs,
              }),
            }))}
          />
          <div aria-hidden />
          <div
            className="text-muted-foreground grid text-xs leading-none tabular-nums"
            // i18n-exempt: a CSS grid template, not words on screen
            style={{ gridTemplateColumns: "repeat(24, minmax(0, 1fr))" }}
          >
            {HOUR_TICKS.map((hour) => (
              // Each label starts on the column its hour is, spanning to the
              // next tick - so "12" sits over midday rather than at whatever
              // fraction of the width `justify-between` left it.
              <span key={hour} style={{ gridColumn: `${hour + 1} / span 6` }}>
                {t("hourTick", { hour })}
              </span>
            ))}
          </div>
        </div>
      )}
    </WidgetFrame>
  );
}
