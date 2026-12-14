"use client";

import { useLocale, useTranslations } from "next-intl";

import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { JOB_STATUSES, type JobStatus } from "@/types/background-jobs";

const TONE: Record<JobStatus, string> = {
  queued: "bg-muted-foreground",
  running: "bg-chart",
  dead: "bg-destructive",
  succeeded: "bg-chart",
  cancelled: "bg-muted-foreground",
};

/** How many jobs are in each state; choosing one filters the table below to it. */
export function JobCounts({
  counts,
  selected,
  onSelect,
}: {
  counts: Record<JobStatus, number> | undefined;
  selected: JobStatus | undefined;
  onSelect: (status: JobStatus | undefined) => void;
}) {
  const t = useTranslations("pages.backgroundJobs");
  const locale = useLocale();
  const compact = new Intl.NumberFormat(locale, { notation: "compact", maximumFractionDigits: 1 });
  const exact = new Intl.NumberFormat(locale);
  // One row of five on a phone too, as one segmented strip: two rows of cards
  // pushed the jobs themselves below the fold.
  return (
    <div className="border-border bg-card grid grid-cols-5 divide-x overflow-hidden rounded-xl border sm:gap-3 sm:divide-x-0 sm:overflow-visible sm:border-0 sm:bg-transparent">
      {JOB_STATUSES.map((status) => (
        <button
          key={status}
          type="button"
          disabled={counts === undefined}
          aria-pressed={selected === status}
          title={counts === undefined ? undefined : exact.format(counts[status])}
          onClick={() => onSelect(selected === status ? undefined : status)}
          className={cn(
            "hover:bg-muted/60 sm:border-border sm:bg-card min-w-0 px-2 py-2.5 text-left transition-colors sm:rounded-xl sm:border sm:p-4",
            selected === status && "bg-muted sm:ring-ring sm:ring-2",
          )}
        >
          <span className="text-muted-foreground flex min-w-0 items-center gap-1 text-[10px] sm:gap-2 sm:text-xs">
            <span
              aria-hidden
              className={cn("size-2 shrink-0 rounded-full max-sm:hidden", TONE[status])}
            />
            <span className="truncate">{t(`status.${status}`)}</span>
          </span>
          <span className="text-foreground mt-1 block text-base font-semibold tabular-nums sm:text-2xl">
            {counts === undefined ? (
              <Skeleton className="h-6 w-10 sm:h-8 sm:w-12" />
            ) : (
              <>
                <span className="sm:hidden">{compact.format(counts[status])}</span>
                <span className="max-sm:hidden">{counts[status]}</span>
              </>
            )}
          </span>
        </button>
      ))}
    </div>
  );
}
