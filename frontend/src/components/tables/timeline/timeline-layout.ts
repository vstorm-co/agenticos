/**
 * Where everything on a timeline goes: records grouped into rows, each bar or
 * marker placed in pixels on the window, and the arrows from a blocker's end to
 * what it blocks. Pure, so the view only draws what this works out.
 */

import { cellDay, daysBetween, type DateKind } from "@/lib/calendar-dates";
import { dayOffset, type TimelineWindow } from "@/lib/timeline-scale";
import type { ColumnDef, TimelineConfig, TimelineItem } from "@/types/tables";

export const ROW_HEIGHT = 36;

export interface Placed {
  item: TimelineItem;
  /** The day the bar starts on; null for a marker. */
  startDay: string | null;
  endDay: string;
  /** Pixels from the window's first day to the bar's left edge, or a marker's centre. */
  left: number;
  /** The bar's width in pixels; 0 for a marker. */
  width: number;
  /** Its status option is coloured yellow. */
  atRisk: boolean;
  /** How much is done, 0 to 100, when a progress column says. */
  progress: number | null;
  /** A marker that draws a line across the view. */
  line: boolean;
}

export interface Group {
  key: string;
  /** The value's name; empty for records with none, null when nothing groups. */
  label: string | null;
  /** What the grouping column is called, for naming the records with no value. */
  column: string;
  items: TimelineItem[];
}

const NO_GROUP = "__none__";

/**
 * Records grouped by the timeline's grouping column, in the column's own order:
 * a choice's options as listed, linked records by name; records with no value last.
 * Without a grouping column every record is in one group with no label.
 */
export function groupItems(
  items: TimelineItem[],
  config: TimelineConfig,
  columns: ColumnDef[],
): Group[] {
  const column = columns.find((candidate) => candidate.id === config.group_by);
  if (!column) return [{ key: NO_GROUP, label: null, column: "", items }];
  const groups = new Map<string, Group>();
  const add = (key: string, label: string, item: TimelineItem) => {
    const group = groups.get(key) ?? { key, label, column: column.label, items: [] };
    group.items.push(item);
    groups.set(key, group);
  };
  for (const item of items) {
    if (column.type === "link") {
      const first = item.record.links?.[column.id]?.[0];
      if (first) add(first.id, first.label, item);
      else add(NO_GROUP, "", item);
      continue;
    }
    const value = item.record.values[column.id];
    const option = column.options.find((candidate) => candidate.id === value);
    if (option) add(option.id, option.label, item);
    else add(NO_GROUP, "", item);
  }
  const order =
    column.type === "link"
      ? [...groups.values()]
          .filter((group) => group.key !== NO_GROUP)
          .sort((a, b) => (a.label as string).localeCompare(b.label as string))
          .map((group) => group.key)
      : column.options.map((option) => option.id);
  return [...order, NO_GROUP].flatMap((key) => {
    const group = groups.get(key);
    return group ? [group] : [];
  });
}

/** One record's bar or marker on the window, `dayWidth` pixels a day. */
export function place(
  item: TimelineItem,
  config: TimelineConfig,
  columns: ColumnDef[],
  kind: DateKind,
  window: TimelineWindow,
  dayWidth: number,
): Placed {
  const values = item.record.values;
  const start = values[config.start_field];
  const endDay = cellDay(values[config.end_field] as string, kind);
  const startDay = typeof start === "string" ? cellDay(start, kind) : null;
  const status = columns.find((column) => column.id === config.status_field);
  const option = status?.options.find((candidate) => candidate.id === values[status.id]);
  const done = config.progress_field ? values[config.progress_field] : null;
  const endOffset = dayOffset(window, endDay);
  if (startDay === null)
    return {
      item,
      startDay,
      endDay,
      left: (endOffset + 0.5) * dayWidth,
      width: 0,
      atRisk: option?.color === "yellow",
      progress: null,
      line: config.line_field !== null && values[config.line_field] === true,
    };
  const startOffset = dayOffset(window, startDay);
  return {
    item,
    startDay,
    endDay,
    left: startOffset * dayWidth,
    width: (Math.max(endOffset, startOffset) - startOffset + 1) * dayWidth,
    atRisk: option?.color === "yellow",
    progress: typeof done === "number" ? Math.min(100, Math.max(0, Math.round(done))) : null,
    line: false,
  };
}

/** Whole days a bar spans after its start: how far its start may move right, or its end left. */
export function spanDays(placed: Placed): number {
  return placed.startDay === null ? 0 : daysBetween(placed.startDay, placed.endDay);
}

export interface Arrow {
  key: string;
  from: { x: number; y: number };
  to: { x: number; y: number };
  /** The dependent starts before its blocker ends. */
  violated: boolean;
}

/** `a` comes before `b`: day keys as written, instants as instants. */
function earlier(a: string, b: string, kind: DateKind): boolean {
  return kind === "date" ? a.slice(0, 10) < b.slice(0, 10) : Date.parse(a) < Date.parse(b);
}

/**
 * The arrows between records on screen, each from a blocker's end to its
 * dependent's start, and which dependents start before a blocker ends.
 * `rows` maps a record id to its row index; records not on screen draw no arrow.
 */
export function dependencyArrows(
  placed: ReadonlyMap<string, Placed>,
  rows: ReadonlyMap<string, number>,
  config: TimelineConfig,
  kind: DateKind,
): { arrows: Arrow[]; early: Map<string, string> } {
  const arrows: Arrow[] = [];
  const early = new Map<string, string>();
  const field = config.dependency_field;
  if (!field) return { arrows, early };
  for (const [id, dependent] of placed) {
    const row = rows.get(id);
    const startsAt = dependent.item.record.values[config.start_field];
    if (row === undefined || typeof startsAt !== "string") continue;
    for (const linked of dependent.item.record.links?.[field] ?? []) {
      const blocker = placed.get(linked.id);
      const blockerRow = rows.get(linked.id);
      if (!blocker || blockerRow === undefined) continue;
      const endsAt = blocker.item.record.values[config.end_field] as string;
      const violated = earlier(startsAt, endsAt, kind);
      if (violated && !early.has(id)) early.set(id, blocker.item.title);
      arrows.push({
        key: `${linked.id}>${id}`,
        from: { x: blocker.left + blocker.width, y: (blockerRow + 0.5) * ROW_HEIGHT },
        to: { x: dependent.left, y: (row + 0.5) * ROW_HEIGHT },
        violated,
      });
    }
  }
  return { arrows, early };
}
