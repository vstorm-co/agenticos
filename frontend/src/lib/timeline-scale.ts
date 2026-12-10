/**
 * The geometry of a timeline view: which days a scale shows, how wide a day is,
 * and the header cells above the bars. Days are `YYYY-MM-DD` keys in the viewer's
 * own time zone, as `calendar-dates.ts` defines them.
 */

import { dayKey, daysBetween, fromDayKey, startOfWeek } from "@/lib/calendar-dates";
import type { TimelineScale } from "@/types/tables";

interface ScaleSpec {
  /** Pixels a day takes. */
  dayWidth: number;
  /** Days one keyboard step or one header cell moves a bar by. */
  unit: number;
}

export const TIMELINE_SCALES: Record<TimelineScale, ScaleSpec> = {
  week: { dayWidth: 32, unit: 1 },
  month: { dayWidth: 10, unit: 7 },
  quarter: { dayWidth: 3, unit: 30 },
};

export interface TimelineWindow {
  /** The first day shown. */
  first: string;
  /** How many days are shown. */
  count: number;
}

function addDays(date: Date, days: number): Date {
  const next = new Date(date);
  next.setDate(next.getDate() + days);
  return next;
}

function addMonths(date: Date, months: number): Date {
  return new Date(date.getFullYear(), date.getMonth() + months, 1);
}

/**
 * The days a scale shows around `anchor`: twelve weeks from the Monday two weeks
 * before it, six months from the month before it, or the four quarters from its own.
 */
export function timelineWindow(scale: TimelineScale, anchor: Date): TimelineWindow {
  if (scale === "week") {
    const first = addDays(startOfWeek(anchor), -14);
    return { first: dayKey(first), count: 84 };
  }
  const first =
    scale === "month"
      ? addMonths(anchor, -1)
      : new Date(anchor.getFullYear(), Math.floor(anchor.getMonth() / 3) * 3, 1);
  const after = addMonths(first, scale === "month" ? 6 : 12);
  return { first: dayKey(first), count: daysBetween(dayKey(first), dayKey(after)) };
}

/**
 * `anchor` one step earlier or later: four weeks, or three months.
 *
 * A month step keeps the day where the target month has it and its last day
 * where it does not, so January 31 steps to April 30 rather than overflowing to
 * May 1, and back again to January.
 */
export function stepTimeline(scale: TimelineScale, anchor: Date, step: -1 | 1): Date {
  if (scale === "week") return addDays(anchor, 28 * step);
  const month = anchor.getMonth() + 3 * step;
  const lastDay = new Date(anchor.getFullYear(), month + 1, 0).getDate();
  return new Date(anchor.getFullYear(), month, Math.min(anchor.getDate(), lastDay));
}

/** The window's days as keys, first to last. */
export function windowDays(window: TimelineWindow): string[] {
  const first = fromDayKey(window.first);
  return Array.from({ length: window.count }, (_, index) => dayKey(addDays(first, index)));
}

export interface HeaderCell {
  key: string;
  label: string;
  /** Days from the window's first day to where the cell starts. */
  offset: number;
  /** Days the cell spans within the window. */
  length: number;
}

/** The cells above the bars: weeks on the week scale, months on the month scale, quarters. */
export function headerCells(
  scale: TimelineScale,
  window: TimelineWindow,
  locale: string,
): HeaderCell[] {
  const cells: HeaderCell[] = [];
  const days = windowDays(window);
  days.forEach((day, index) => {
    const date = fromDayKey(day);
    const starts =
      index === 0 ||
      (scale === "week"
        ? date.getDay() === 1
        : date.getDate() === 1 && (scale === "month" || date.getMonth() % 3 === 0));
    if (!starts) {
      (cells[cells.length - 1] as HeaderCell).length += 1;
      return;
    }
    const label =
      scale === "week"
        ? date.toLocaleDateString(locale, { day: "numeric", month: "short" })
        : scale === "month"
          ? date.toLocaleDateString(locale, { month: "long", year: "numeric" })
          : `Q${Math.floor(date.getMonth() / 3) + 1} ${date.getFullYear()}`;
    cells.push({ key: day, label, offset: index, length: 1 });
  });
  return cells;
}

export interface HeaderTick extends HeaderCell {
  /** A Saturday or Sunday on the week scale, shaded under the bars. */
  weekend: boolean;
}

/**
 * The finer row under the header cells, and the grid it draws down the bars: each
 * day on the week scale, each week (by its Monday's date) on the month scale, each
 * month on the quarter scale.
 */
export function headerTicks(
  scale: TimelineScale,
  window: TimelineWindow,
  locale: string,
): HeaderTick[] {
  const ticks: HeaderTick[] = [];
  windowDays(window).forEach((day, index) => {
    const date = fromDayKey(day);
    const starts =
      index === 0 ||
      scale === "week" ||
      (scale === "month" ? date.getDay() === 1 : date.getDate() === 1);
    if (!starts) {
      (ticks[ticks.length - 1] as HeaderTick).length += 1;
      return;
    }
    ticks.push({
      key: day,
      label:
        scale === "quarter"
          ? date.toLocaleDateString(locale, { month: "short" })
          : String(date.getDate()),
      offset: index,
      length: 1,
      weekend: scale === "week" && (date.getDay() === 0 || date.getDay() === 6),
    });
  });
  return ticks;
}

/** Where a day sits in the window, in days from its first; may fall outside it. */
export function dayOffset(window: TimelineWindow, day: string): number {
  return daysBetween(window.first, day);
}
