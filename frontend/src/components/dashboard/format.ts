/** Small display formatters shared by the dashboard's widgets. Money is `useMoney()`. */

/** Milliseconds as human latency: 850 ms below a second, seconds above. */
export function formatMs(ms: number | null, locale: string): string {
  if (ms === null) return "—";
  // Rounded before the unit is chosen: 999.6 rounds to a second, not to "1000 ms".
  if (Math.round(ms) < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toLocaleString(locale, { maximumFractionDigits: 1 })} s`;
}

/** A fraction in [0, 1] as a locale-formatted whole-number percent. */
export function formatShare(share: number, locale: string): string {
  return new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 0 }).format(
    share,
  );
}

/** Percent change vs a previous value; null when there is nothing to compare. */
export function deltaPercent(current: number, previous: number): number | null {
  if (previous <= 0) return null;
  return Math.round(((current - previous) / previous) * 100);
}
