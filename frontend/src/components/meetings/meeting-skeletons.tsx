"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

import { Skeleton } from "@/components/ui";

// A call row's own paddings and gaps, as `upcoming-call.tsx` draws them.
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
