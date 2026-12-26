import { scheduleSummary } from "@/lib/trigger-format";
import type { Trigger } from "@/types/triggers";

type Scheduled = Pick<
  Trigger,
  | "next_fire_at"
  | "ends_at"
  | "schedule_kind"
  | "interval_seconds"
  | "cron_expression"
  | "time_zone"
>;

/** A run to come: a calendar day at the schedule's own clock time, or an exact moment. */
export type NextFire = { kind: "day"; day: Date; time: string } | { kind: "moment"; at: Date };

const DAY_MS = 86_400_000;
/** Far enough for the third 31st of a month. */
const HORIZON_DAYS = 200;

/** The calendar day a moment falls on in a time zone, held as that day's UTC midnight. */
function dayIn(moment: Date, timeZone: string): Date {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(moment);
  return new Date(`${parts}T00:00:00Z`);
}

/** The moment a clock in `timeZone` shows `time` on a calendar day. */
function momentOf(day: Date, time: string, timeZone: string): number {
  const [hour = 0, minute = 0] = time.split(":").map(Number);
  const wall = day.getTime() + (hour * 60 + minute) * 60_000;
  const shown = new Intl.DateTimeFormat("en-US", {
    timeZone,
    hourCycle: "h23",
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
    second: "numeric",
  });
  const offset = (at: number) => {
    const part = Object.fromEntries(
      shown.formatToParts(at).map(({ type, value }) => [type, Number(value)]),
    );
    return (
      Date.UTC(
        part.year ?? 0,
        (part.month ?? 1) - 1,
        part.day,
        part.hour,
        part.minute,
        part.second,
      ) - at
    );
  };
  // Asked twice, so a day whose clocks change uses the offset of the run itself.
  return wall - offset(wall - offset(wall));
}

/**
 * The next runs of a schedule, starting from the one the server announced.
 *
 * The server says only when it fires next. The runs after it follow from a cadence
 * the schedule builder writes; for a hand-written expression just the first is
 * known, and guessing the rest would put wrong dates on screen. Days are counted on
 * the calendar rather than in hours, so a clock change does not move them.
 */
export function nextFires(trigger: Scheduled, count = 3): NextFire[] {
  if (!trigger.next_fire_at) return [];
  const first = new Date(trigger.next_fire_at);
  const ends = trigger.ends_at ? new Date(trigger.ends_at) : null;
  const summary = scheduleSummary(trigger);

  if (trigger.schedule_kind !== "cron" && trigger.interval_seconds) {
    const step = trigger.interval_seconds * 1000;
    return Array.from({ length: count }, (_, index) => new Date(first.getTime() + index * step))
      .filter((at) => ends === null || at <= ends)
      .map((at) => ({ kind: "moment", at }));
  }
  const fires =
    summary.kind === "cronDaily"
      ? () => true
      : summary.kind === "cronWeekly"
        ? (day: Date) => summary.weekdays.includes(day.getUTCDay())
        : summary.kind === "cronMonthly"
          ? (day: Date) => day.getUTCDate() === summary.day
          : null;
  if (fires === null || !("time" in summary)) return [{ kind: "moment", at: first }];

  const zone = trigger.time_zone ?? "UTC";
  const start = dayIn(first, zone).getTime();
  const days: NextFire[] = [];
  for (let offset = 0; offset < HORIZON_DAYS && days.length < count; offset += 1) {
    const day = new Date(start + offset * DAY_MS);
    if (offset > 0 && !fires(day)) continue;
    // The first run is the server's own moment; the rest are worked out here.
    const at = offset === 0 ? first.getTime() : momentOf(day, summary.time, zone);
    if (ends !== null && at > ends.getTime()) break;
    days.push({ kind: "day", day, time: summary.time });
  }
  return days;
}
