/**
 * The console's number and date display formatters. Money is `useMoney()` from
 * `@/lib/money`, which converts to the reporting currency and follows the same
 * grouping; nothing else formats a figure for a reader.
 *
 * Display only - never parse, compare or do arithmetic with what these return.
 */

const numberFormats = new Map<string, Intl.NumberFormat>();

/**
 * A number as `locale` writes it, thousands always grouped: `8,000` beside
 * `12,000`, never `8000` beside it - Polish and Spanish leave a four-digit
 * number ungrouped by default, so one column read in two styles.
 *
 * `maximumFractionDigits` defaults to two; a table cell passes enough to show
 * every digit it stores.
 */
export function formatNumber(value: number, locale: string, maximumFractionDigits = 2): string {
  const key = `${locale}|${maximumFractionDigits}`;
  let format = numberFormats.get(key);
  if (format === undefined) {
    format = new Intl.NumberFormat(locale, { maximumFractionDigits, useGrouping: "always" });
    numberFormats.set(key, format);
  }
  return format.format(value);
}

const dateFormats = new Map<string, Intl.DateTimeFormat>();

/**
 * A record's date (`2026-10-04`) or date-time (an ISO instant) as `locale`
 * writes it - "Oct 4, 2026", "4 paź 2026" - and a date-time with its time in
 * the reader's own zone. A date has no zone, so it reads as the day it names.
 * Null when `value` is not a date.
 */
export function formatRecordDate(
  value: string,
  locale: string,
  kind: "date" | "datetime" = "datetime",
): string | null {
  const date = new Date(kind === "date" && !value.includes("T") ? `${value}T00:00:00Z` : value);
  if (Number.isNaN(date.getTime())) return null;
  const key = `${locale}|${kind}`;
  let format = dateFormats.get(key);
  if (format === undefined) {
    format = new Intl.DateTimeFormat(locale, {
      dateStyle: "medium",
      timeStyle: kind === "datetime" ? "short" : undefined,
      timeZone: kind === "date" ? "UTC" : undefined,
    });
    dateFormats.set(key, format);
  }
  return format.format(date);
}
