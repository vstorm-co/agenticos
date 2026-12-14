/**
 * Date arithmetic for a calendar view, in the viewer's own time zone.
 *
 * A day is a `YYYY-MM-DD` key. A `date` cell already is one and never shifts: it
 * names a day, not an instant. A `datetime` cell is an instant and lands on the
 * viewer's local day. Moving a record by whole days keeps a `datetime`'s local
 * clock time, so a 09:00 meeting dragged across a daylight-saving change is still
 * at 09:00.
 */

import type { CalendarMode } from "@/types/tables";

export type DateKind = "date" | "datetime";

const pad = (value: number) => String(value).padStart(2, "0");

/** The viewer's IANA time zone, as the server reads a local day in. */
export function readerTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

/** The viewer's local day of `date`. */
export function dayKey(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** Local midnight of a day key. */
export function fromDayKey(key: string): Date {
  const [year, month, day] = key.split("-").map(Number) as [number, number, number];
  return new Date(year, month - 1, day);
}

function addDays(date: Date, days: number): Date {
  const next = new Date(date);
  next.setDate(next.getDate() + days);
  return next;
}

/** The Monday on or before `date`, at local midnight. */
export function startOfWeek(date: Date): Date {
  const midnight = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  return addDays(midnight, -((midnight.getDay() + 6) % 7));
}

/** The days a mode shows around `anchor`: six whole weeks for a month, seven days, or one. */
export function visibleDays(mode: CalendarMode, anchor: Date): string[] {
  const first =
    mode === "month"
      ? startOfWeek(new Date(anchor.getFullYear(), anchor.getMonth(), 1))
      : mode === "week"
        ? startOfWeek(anchor)
        : new Date(anchor.getFullYear(), anchor.getMonth(), anchor.getDate());
  const count = mode === "month" ? 42 : mode === "week" ? 7 : 1;
  return Array.from({ length: count }, (_, index) => dayKey(addDays(first, index)));
}

/** `anchor` one step earlier or later: a month, a week or a day. */
export function stepAnchor(mode: CalendarMode, anchor: Date, step: -1 | 1): Date {
  if (mode === "month") return new Date(anchor.getFullYear(), anchor.getMonth() + step, 1);
  return addDays(anchor, mode === "week" ? 7 * step : step);
}

/** An instant as ISO 8601 with the viewer's own offset, as the range read asks for it. */
export function localIso(date: Date): string {
  const offset = -date.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  const hours = pad(Math.floor(Math.abs(offset) / 60));
  const minutes = pad(Math.abs(offset) % 60);
  return (
    `${dayKey(date)}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}` +
    `${sign}${hours}:${minutes}`
  );
}

/** The range `days` covers, from the first day's midnight to the midnight after the last. */
export function rangeOf(days: string[]): { from: string; to: string } {
  const first = fromDayKey(days[0] as string);
  const after = addDays(fromDayKey(days[days.length - 1] as string), 1);
  return { from: localIso(first), to: localIso(after) };
}

/** The local day a cell falls on: a date as written, an instant where the viewer is. */
export function cellDay(value: string, kind: DateKind): string {
  return kind === "date" ? value.slice(0, 10) : dayKey(new Date(value));
}

/** Whole days from one day key to another. */
export function daysBetween(from: string, to: string): number {
  const [a, b] = [from, to].map((key) => {
    const [year, month, day] = key.split("-").map(Number) as [number, number, number];
    return Date.UTC(year, month - 1, day);
  }) as [number, number];
  return Math.round((b - a) / 86_400_000);
}

/** `value` moved by whole days, keeping a `datetime`'s local clock time. */
export function shiftCell(value: string, days: number, kind: DateKind): string {
  if (kind === "date") return dayKey(addDays(fromDayKey(value.slice(0, 10)), days));
  return addDays(new Date(value), days).toISOString();
}

/** What a record created on an empty day starts at: the day, or nine in its morning. */
export function cellForDay(key: string, kind: DateKind): string {
  if (kind === "date") return key;
  const morning = fromDayKey(key);
  morning.setHours(9);
  return morning.toISOString();
}

/** The local clock time of an instant, for a timed entry; empty for a whole day. */
export function timeOf(value: string, kind: DateKind, locale: string): string {
  if (kind === "date") return "";
  return new Date(value).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
}

/** The days an entry covers among `days`, from its start to its end (or its start alone). */
export function coveredDays(
  start: string,
  end: string | null,
  kind: DateKind,
  days: readonly string[],
): string[] {
  const first = cellDay(start, kind);
  const last = end === null ? first : cellDay(end, kind);
  return days.filter((day) => day >= first && day <= (last < first ? first : last));
}
