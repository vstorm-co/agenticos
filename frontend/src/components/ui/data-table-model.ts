import type { ReactNode } from "react";

/**
 * What a column holds. It decides how the heading's menu words a sort ("Newest
 * first", never "descending") and which filter it can offer.
 */
export type ColumnKind = "text" | "number" | "duration" | "date" | "choice" | "status";

export type ColumnValue = string | number | null | undefined;

export interface ColumnOption {
  value: string;
  label: string;
  icon?: ReactNode;
}

/** A filter the server applies: the caller owns what is chosen and asks for the rows again. */
export interface ServerFilter {
  options: readonly ColumnOption[];
  value: readonly string[];
  onChange: (value: string[]) => void;
  /** Several values at once. Without it a second choice replaces the first. */
  multiple?: boolean;
}

export interface Column<T> {
  /** Stable key for the column. Server-side sorting and filtering send it as-is. */
  key: string;
  header: ReactNode;
  /** The heading in plain words, where `header` is more than text. */
  stackedLabel?: string;
  cell: (row: T) => ReactNode;
  align?: "left" | "right" | "center";
  /** Extra classes for the <td>/<th> (e.g. width, hidden on mobile). */
  className?: string;
  /**
   * Hide this column below the given breakpoint so low-priority columns
   * collapse on small screens instead of forcing horizontal scroll.
   * Omit to keep the column always visible.
   */
  hideBelow?: "sm" | "md" | "lg";
  /** Turns the heading into a menu that sorts, filters, groups and hides the column. */
  kind?: ColumnKind;
  /**
   * What the table sorts, filters and groups this column by: an ISO time for a
   * `date`, seconds for a `duration`, a stable key for a `choice` or a `status`.
   * Null or undefined is "no value", which sorts last in both directions.
   *
   * Only for a list the table holds whole. A list the server pages leaves it out -
   * sorting or filtering the rows of one page would claim an answer about all of
   * them - and gives `sortable` and `filter` instead.
   */
  value?: (row: T) => ColumnValue;
  /** What a `choice` or `status` value reads as. Without it the value itself is shown. */
  optionLabel?: (value: string) => string;
  /** Drawn before a value in the menu and over its group: a face, a status dot. */
  optionIcon?: (value: string) => ReactNode;
  /** The values that have an order of their own, first to last: roles, or states from worst to best. */
  order?: readonly string[];
  /** What a row without a value reads as in the menu. */
  missingLabel?: string;
  /** The column's sum over the rows that match, on the menu's last line. */
  total?: (rows: readonly T[]) => ReactNode;
  filter?: ServerFilter;
  /** Offered in the list of columns but not shown until someone picks it. */
  startsHidden?: boolean;
  /** The server can order by this column; takes `onSort` on the table. */
  sortable?: boolean;
  /**
   * This column's cell in a footer row under the records - a sum, a count.
   * The row is drawn when any column has one, pinned to the bottom of a
   * `fillHeight` table so it stays in view while the rows scroll, and scrolled
   * sideways with them so each figure stays under its column.
   */
  footer?: ReactNode;
}

export interface TableSort {
  by: string;
  dir: "asc" | "desc";
}

/** Chosen values, or the text a column has to contain. */
export type Filter = readonly string[] | string;

/** The key of rows without a value, in filters and groups. */
export const MISSING = "";

export const DATE_RANGES = ["today", "week", "month"] as const;
type DateRange = (typeof DATE_RANGES)[number];
const DAY_MS = 86_400_000;

export function columnLabel<T>(column: Column<T>): string {
  return typeof column.header === "string" && column.header
    ? column.header
    : (column.stackedLabel ?? column.key);
}

function isMissing(value: ColumnValue): value is null | undefined | "" {
  return value === null || value === undefined || value === "";
}

/** The value as a filter or a group names it. */
export function valueKey<T>(column: Column<T>, row: T): string {
  const value = column.value?.(row);
  return isMissing(value) ? MISSING : String(value);
}

export function hasValues<T>(column: Column<T>, rows: readonly T[]): boolean {
  return column.value === undefined || rows.some((row) => !isMissing(column.value?.(row)));
}

/** Where a value stands in the column's order: a number, or text to compare. */
function sortKey<T>(column: Column<T>, row: T): string | number | null {
  const value = column.value?.(row);
  if (isMissing(value)) return null;
  if (column.kind === "date") {
    const time = typeof value === "number" ? value : Date.parse(value);
    return Number.isNaN(time) ? null : time;
  }
  if (column.kind === "choice" || column.kind === "status") {
    const key = String(value);
    if (column.order) {
      const rank = column.order.indexOf(key);
      return rank === -1 ? column.order.length : rank;
    }
    return column.optionLabel?.(key) ?? key;
  }
  return value;
}

export function sortRows<T>(
  rows: readonly T[],
  column: Column<T>,
  dir: TableSort["dir"],
  locale: string,
): T[] {
  const collator = new Intl.Collator(locale, { numeric: true, sensitivity: "base" });
  return rows
    .map((row) => ({ row, key: sortKey(column, row) }))
    .sort((a, b) => {
      if (a.key === null || b.key === null) return Number(a.key === null) - Number(b.key === null);
      const order =
        typeof a.key === "number" && typeof b.key === "number"
          ? a.key - b.key
          : collator.compare(String(a.key), String(b.key));
      return dir === "asc" ? order : -order;
    })
    .map((entry) => entry.row);
}

/**
 * The rows with each value's rows together, in the column's order. Two values may
 * rank the same (roles an organization made itself), so the order alone would mix them.
 */
export function groupRows<T>(rows: readonly T[], column: Column<T>, locale: string): T[] {
  const groups = new Map<string, T[]>();
  const firsts: T[] = [];
  for (const row of rows) {
    const key = valueKey(column, row);
    const group = groups.get(key);
    if (group) group.push(row);
    else {
      groups.set(key, [row]);
      firsts.push(row);
    }
  }
  return sortRows(firsts, column, "asc", locale).flatMap(
    (row) => groups.get(valueKey(column, row)) ?? [],
  );
}

/** Midnight today for "today", so a run from last evening is not in it. */
function rangeStart(range: DateRange, now: number): number {
  if (range === "today") return new Date(now).setHours(0, 0, 0, 0);
  return now - (range === "week" ? 7 : 30) * DAY_MS;
}

/** Every range ends with today: an expiry next year is not in the last 7 days. */
function rangeEnd(now: number): number {
  return new Date(now).setHours(24, 0, 0, 0);
}

export function matches<T>(column: Column<T>, filter: Filter, row: T, now: number): boolean {
  if (filter.length === 0) return true;
  if (typeof filter === "string")
    return String(column.value?.(row) ?? "")
      .toLocaleLowerCase()
      .includes(filter.toLocaleLowerCase());
  if (column.kind === "date") {
    const time = sortKey(column, row);
    return filter.some((entry) =>
      entry === MISSING
        ? time === null
        : typeof time === "number" &&
          time >= rangeStart(entry as DateRange, now) &&
          time < rangeEnd(now),
    );
  }
  return filter.includes(valueKey(column, row));
}

/** Every value the rows hold, in the column's own order, the missing one last. */
export function columnOptions<T>(
  column: Column<T>,
  rows: readonly T[],
  missing: string,
  locale: string,
): ColumnOption[] {
  const byKey = new Map(rows.map((row) => [valueKey(column, row), row]));
  return sortRows([...byKey.values()], column, "asc", locale).map((row) => {
    const value = valueKey(column, row);
    if (value === MISSING) return { value, label: missing };
    return {
      value,
      label: column.optionLabel?.(value) ?? value,
      icon: column.optionIcon?.(value),
    };
  });
}

/** What the heading sorts by first: the newest, the highest, A before Z. */
export function sortDirections(column: { kind?: ColumnKind; order?: readonly string[] }) {
  if (column.kind === "status") return ["asc"] as const;
  if (column.kind === "text" || column.kind === "choice") return ["asc", "desc"] as const;
  return ["desc", "asc"] as const;
}
