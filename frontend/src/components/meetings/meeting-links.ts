import { ROUTES } from "@/lib/constants";
import { formatDate } from "@/lib/utils";

/**
 * A promised day as the reader's locale writes it. Read as local time, without the `Z`
 * that would make it UTC midnight - the day before, west of Greenwich.
 */
export function formatDay(day: string, locale: string): string {
  return formatDate(new Date(`${day}T12:00:00`), locale);
}

/** The meeting opened on the line an item was said in, in the version that line is in. */
export function sourceLink(meetingId: string, version: number | null, line: number): string {
  const params = new URLSearchParams({ line: String(line) });
  if (version !== null) params.set("version", String(version));
  return `${ROUTES.MEETINGS}/${meetingId}?${params.toString()}`;
}
