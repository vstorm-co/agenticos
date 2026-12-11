/**
 * The detail panel's weekly chart as data: which form it takes, what each column
 * draws, the scale, and the totals its key gives. Kept apart from the markup so the
 * rules - a week not kept is never zero, a zero inside a series is a stub - are
 * checked without a browser.
 */

import type {
  ActivityMarker,
  ActivityMeasure,
  HousekeepingActivity,
  HousekeepingResourceType,
} from "@/lib/housekeeping-api";

/** Teal marks the series that costs money, indigo one that counts use. */
export type Tone = "teal" | "indigo";

/**
 * `stacked`: an agent's runs split into those on the flagged model and the rest.
 * `paired`: two series side by side. `single`: one series.
 */
export type ChartForm = "stacked" | "paired" | "single";

/** A bar segment, its height as a share of the scale. */
export interface Segment {
  measure: ActivityMeasure | "flagged" | "other";
  tone: Tone;
  value: number;
  share: number;
}

export interface Column {
  weekStart: string;
  kept: boolean;
  /** The week still running, drawn lighter because it is incomplete. */
  current: boolean;
  /** Side by side for a paired chart; bottom to top for a stacked one. */
  segments: Segment[];
  costUsd: string | null;
}

export interface SeriesTotal {
  measure: ActivityMeasure | "flagged" | "other";
  tone: Tone;
  total: number;
}

/** A marker placed on the week it falls in, or before the window. */
export interface PlacedMarker {
  marker: ActivityMarker;
  /** The column it falls in; null when it falls before the first week. */
  column: number | null;
}

export interface ChartModel {
  form: ChartForm;
  columns: Column[];
  /** The y scale's ticks, bottom first: zero, a midpoint and the top. */
  ticks: number[];
  totals: SeriesTotal[];
  /** Every kept week counted nothing. */
  empty: boolean;
  markers: PlacedMarker[];
}

/** The types whose main series is what they spend money on. */
const COSTED: ReadonlySet<HousekeepingResourceType> = new Set([
  "agent",
  "routine",
  "watch",
  "workflow",
  "knowledge_base",
  "model_profile",
  "eval_suite",
]);

const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

/** The smallest whole number at or above `value` that splits into two even halves. */
function niceTop(value: number): number {
  if (value <= 2) return 2;
  const step = 10 ** Math.floor(Math.log10(value / 2));
  const half = Math.ceil(value / 2 / step) * step;
  return half * 2;
}

function weekOf(weekStarts: readonly string[], at: string): number | null {
  const time = new Date(at).getTime();
  const first = new Date(`${weekStarts[0]}T00:00:00`).getTime();
  if (time < first) return null;
  const index = Math.floor((time - first) / WEEK_MS);
  return Math.min(index, weekStarts.length - 1);
}

/**
 * What the chart draws for one resource's activity. The last week is the one still
 * running; the server always keeps it, so at least one week has counts.
 */
export function chartModel(
  type: HousekeepingResourceType,
  activity: HousekeepingActivity,
): ChartModel {
  const stacked = activity.weeks.some((week) => week.flagged !== null && week.flagged > 0);
  const form: ChartForm = stacked ? "stacked" : activity.secondary ? "paired" : "single";
  const primaryTone: Tone = COSTED.has(type) ? "teal" : "indigo";
  const kept = activity.weeks.filter((week) => week.kept);
  const parts = (week: (typeof activity.weeks)[number]): Omit<Segment, "share">[] => {
    const primary = week.primary ?? 0;
    if (form === "stacked") {
      const flagged = week.flagged ?? 0;
      return [
        { measure: "flagged", tone: "teal", value: flagged },
        { measure: "other", tone: "indigo", value: Math.max(0, primary - flagged) },
      ];
    }
    const lead = { measure: activity.primary, tone: primaryTone, value: primary };
    return form === "paired"
      ? [lead, { measure: activity.secondary!, tone: "indigo", value: week.secondary ?? 0 }]
      : [lead];
  };
  const heights = kept.map((week) => {
    const values = parts(week).map((part) => part.value);
    return form === "stacked" ? values.reduce((a, b) => a + b, 0) : Math.max(...values);
  });
  const top = niceTop(Math.max(0, ...heights));
  const columns = activity.weeks.map((week, index) => ({
    weekStart: week.week_start,
    kept: week.kept,
    current: index === activity.weeks.length - 1,
    segments: week.kept ? parts(week).map((part) => ({ ...part, share: part.value / top })) : [],
    costUsd: week.cost_usd,
  }));
  const totals = parts(activity.weeks[0]!).map((part, index) => ({
    measure: part.measure,
    tone: part.tone,
    total: kept.reduce((sum, week) => sum + parts(week)[index]!.value, 0),
  }));
  return {
    form,
    columns,
    ticks: [0, top / 2, top],
    totals,
    empty: heights.every((height) => height === 0),
    markers: activity.markers.map((marker) => ({
      marker,
      column: weekOf(
        activity.weeks.map((week) => week.week_start),
        marker.at,
      ),
    })),
  };
}
