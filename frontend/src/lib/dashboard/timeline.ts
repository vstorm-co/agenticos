import type { TimeBucket, UsageStats } from "@/types/stats";

const DAY_SECONDS = 86_400;

/** The window's buckets, at the step the server chose, or none on a sliced response. */
export function timelineOf(usage: UsageStats | null | undefined): TimeBucket[] {
  return usage?.timeline?.buckets ?? [];
}

/**
 * What a bucket is called on a chart's axis, at the timeline's step.
 *
 * A day step names the UTC day ("Oct 14"), because the server bins whole days
 * in UTC. A finer step names the reader's
 * own clock time, and the day as well once the buckets cross midnight, so
 * "15:00" is never ambiguous between yesterday and today.
 */
export function bucketLabeller(
  usage: UsageStats | null | undefined,
  locale: string,
): (bucket: TimeBucket) => string {
  const step = usage?.timeline?.step_seconds ?? DAY_SECONDS;
  if (step >= DAY_SECONDS) {
    const day = new Intl.DateTimeFormat(locale, {
      month: "short",
      day: "numeric",
      timeZone: "UTC",
    });
    return (bucket) => day.format(new Date(bucket.start));
  }
  const buckets = timelineOf(usage);
  const days = new Set(buckets.map((bucket) => new Date(bucket.start).toDateString()));
  const format = new Intl.DateTimeFormat(locale, {
    ...(days.size > 1 ? { month: "short", day: "numeric" } : {}),
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  return (bucket) => format.format(new Date(bucket.start));
}
