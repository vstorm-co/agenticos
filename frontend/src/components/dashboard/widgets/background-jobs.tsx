"use client";

import { useLocale, useTranslations } from "next-intl";

import { useBackgroundJobsActivity } from "@/hooks/use-background-jobs";
import { cn } from "@/lib/utils";
import { DayBars } from "../primitives/day-bars";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** What the workers finished in the last day, hour by hour, and what they gave up on. */
export function BackgroundJobsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.background-jobs");
  const locale = useLocale();
  const { data, isPending, error, refetch } = useBackgroundJobsActivity("day");
  const hour = new Intl.DateTimeFormat(locale, {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const buckets = data?.buckets ?? [];
  const sum = (of: (bucket: (typeof buckets)[number]) => number) =>
    buckets.reduce((total, bucket) => total + of(bucket), 0);
  const finished = sum((bucket) => bucket.succeeded + bucket.cancelled + bucket.dead);
  const failed = sum((bucket) => bucket.dead);

  return (
    <WidgetFrame title={title} suffix={t("window")} seeAll={seeAll} options={options}>
      {isPending ? (
        <WidgetSkeleton shape="bars" />
      ) : error || !data ? (
        <WidgetErrorBody onRetry={() => void refetch()} />
      ) : finished === 0 ? (
        <WidgetEmpty widget="background-jobs" />
      ) : (
        <>
          <dl className="mb-4 flex gap-8">
            {(
              [
                ["finished", finished],
                ["failed", failed],
              ] as const
            ).map(([key, value]) => (
              <div key={key}>
                <dt className="text-muted-foreground text-xs">{t(key)}</dt>
                <dd
                  className={cn(
                    "text-[1.375rem] leading-7 font-semibold tracking-tight tabular-nums",
                    key === "failed" && value > 0 && "text-destructive-ink",
                  )}
                >
                  {value.toLocaleString(locale)}
                </dd>
              </div>
            ))}
          </dl>
          <DayBars
            className="min-h-40 flex-1"
            label={title}
            format={(value) => value.toLocaleString(locale)}
            bars={buckets.map((bucket) => {
              const value = bucket.succeeded + bucket.cancelled + bucket.dead;
              const when = hour.format(new Date(bucket.start));
              return {
                key: bucket.start,
                label: when,
                value,
                failed: bucket.dead,
                said: `${when}: ${t("said", { count: value, failed: bucket.dead })}`,
              };
            })}
          />
        </>
      )}
    </WidgetFrame>
  );
}
