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

/** The smallest whole number at or above `value` that splits into two even halves. */
function niceTop(value: number): number {
  if (value <= 2) return 2;
  const step = 10 ** Math.floor(Math.log10(value / 2));
  const half = Math.ceil(value / 2 / step) * step;
  return half * 2;
}

/**
 * The zone a member's weeks are cut in, as the server reads it: their own, or UTC when
 * they set none or one this browser does not know.
 */
export function zoneOf(name: string | null | undefined): string {
  if (!name) return "UTC";
  try {
    new Intl.DateTimeFormat("en", { timeZone: name });
    return name;
  } catch {
    return "UTC";
  }
}

/** The week a moment falls in, by its calendar date in `timeZone`; null before the first. */
function weekOf(weekStarts: readonly string[], at: string, timeZone: string): number | null {
  const day = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(at));
  let column: number | null = null;
  weekStarts.forEach((start, index) => {
    if (start <= day) column = index;
  });
  return column;
}

/**
 * What the chart draws for one resource's activity. The last week is the one still
 * running; the server always keeps it, so at least one week has counts.
 */
export function chartModel(
  type: HousekeepingResourceType,
  activity: HousekeepingActivity,
  timeZone = "UTC",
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
        timeZone,
      ),
    })),
  };
}

/** How many weeks wide a marker's label may be. */
export const LABEL_SPAN = 4;

/** One label above the chart: the events it names and the line it hangs from. */
export interface EventLabel {
  markers: ActivityMarker[];
  /** The line is this column's right edge. */
  column: number;
  /** `before` ends the label at its line, over the week; `after` starts it there. */
  side: "before" | "after";
}

/**
 * The labels for the markers inside the window, left to right, none overlapping:
 * each is at most `LABEL_SPAN` weeks wide, and a group with no room beside its line
 * joins the label before it, which then counts its events.
 */
export function eventLabels(markers: PlacedMarker[], columns: number): EventLabel[] {
  const byColumn = new Map<number, ActivityMarker[]>();
  for (const { marker, column } of markers) {
    if (column !== null) byColumn.set(column, [...(byColumn.get(column) ?? []), marker]);
  }
  const labels: EventLabel[] = [];
  let free = 0;
  for (const [column, events] of [...byColumn].sort(([a], [b]) => a - b)) {
    const line = column + 1;
    const last = labels.at(-1);
    if (line - LABEL_SPAN >= free) {
      labels.push({ markers: events, column, side: "before" });
      free = line;
    } else if (last === undefined || (line >= free && line + LABEL_SPAN <= columns)) {
      labels.push({ markers: events, column, side: "after" });
      free = line + LABEL_SPAN;
    } else {
      last.markers = [...last.markers, ...events];
    }
  }
  return labels;
}
