/** A translator that knows the `chat.days` keys. */
type Translate = (key: "today" | "yesterday") => string;

function startOfDay(at: Date): number {
  return new Date(at.getFullYear(), at.getMonth(), at.getDate()).getTime();
}

/** "Today", "Yesterday", "Monday, 12 October" - with the year once it is not this one. */
export function dayLabel(at: Date, now: Date, locale: string, t: Translate): string {
  const days = Math.round((startOfDay(now) - startOfDay(at)) / 86_400_000);
  if (days === 0) return t("today");
  if (days === 1) return t("yesterday");
  return new Intl.DateTimeFormat(locale, {
    weekday: "long",
    day: "numeric",
    month: "long",
    ...(at.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }),
  }).format(at);
}

/** A pause this long between two messages is a new stretch of the conversation. */
const STRETCH_GAP_MS = 60 * 60 * 1000;

/**
 * Whether the transcript says the time before message `index` (#3959).
 *
 * The time is no longer under every message, so it is said where it matters,
 * as a messenger does: above the first message, at every change of day, and
 * after an hour in which nobody wrote. A room has the time beside every name,
 * so it passes no pause and is told of the days alone.
 */
export function startsAStretch(
  timestamps: Date[],
  index: number,
  preceding?: Date,
  pause = STRETCH_GAP_MS,
): boolean {
  const at = timestamps[index];
  if (at === undefined) return false;
  const previous = timestamps[index - 1] ?? preceding;
  if (previous === undefined) return true;
  return startOfDay(at) !== startOfDay(previous) || at.getTime() - previous.getTime() >= pause;
}
