"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import { Skeleton } from "@/components/ui";

// The rows' own paddings and gaps: `meeting-list.tsx` and `upcoming-call.tsx`.
const MEETING_ROW = "flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 sm:px-5";
const CALL_ROW = "flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 sm:px-5";

/** One `role="status"` for the whole placeholder, so it is announced once. */
function Loading({ children }: { children: ReactNode }) {
  const t = useTranslations("states");
  return (
    <div role="status" aria-busy="true" aria-label={t("loading")}>
      {children}
    </div>
  );
}

/** The meetings list while it loads: its rows, with the paddings and columns they have. */
export function MeetingListSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <Loading>
      <ul className="divide-border divide-y">
        {Array.from({ length: rows }, (_, index) => (
          <li key={index} className={MEETING_ROW}>
            {/* Each bar sits in a box as tall as the line it stands for, so a row is as
                tall as a loaded one. */}
            <span className="flex h-6 min-w-0 flex-1 items-center">
              <Skeleton className="h-4 w-56" />
            </span>
            <Skeleton className="h-5 w-16 rounded-full" />
            <Skeleton className="h-3 w-14" />
            <span className="flex w-36 justify-end">
              <Skeleton className="h-3 w-28" />
            </span>
          </li>
        ))}
      </ul>
    </Loading>
  );
}

/** The calendar tab while it loads: the rule's two fields, then the calls under it. */
export function UpcomingCallsSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <Loading>
      <div className="grid gap-4 px-4 py-4 sm:grid-cols-2 sm:px-5">
        {[0, 1].map((field) => (
          <div key={field} className="space-y-1.5">
            <span className="flex h-6 items-center">
              <Skeleton className="h-4 w-28" />
            </span>
            <Skeleton className="h-(--control-height) w-full rounded-xl" />
          </div>
        ))}
      </div>
      <ul className="divide-border border-border divide-y border-t">
        {Array.from({ length: rows }, (_, index) => (
          <li key={index} className={CALL_ROW}>
            <div className="min-w-0 flex-1">
              <span className="flex h-6 items-center">
                <Skeleton className="h-4 w-48" />
              </span>
              <span className="flex h-4 items-center">
                <Skeleton className="h-3 w-40" />
              </span>
            </div>
            <Skeleton className="h-8 w-20 rounded-xl" />
          </li>
        ))}
      </ul>
    </Loading>
  );
}
