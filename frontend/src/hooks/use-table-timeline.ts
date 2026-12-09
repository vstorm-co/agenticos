"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { rangeOf } from "@/lib/calendar-dates";
import { qk } from "@/lib/query-keys";
import { readTimeline } from "@/lib/table-views-api";
import { windowDays, type TimelineWindow } from "@/lib/timeline-scale";

/**
 * One timeline view's bars, markers and records with no end over the window on
 * screen. The previous window stays on screen while the next loads.
 */
export function useTableTimeline(tableId: string, viewId: string, window: TimelineWindow) {
  const days = windowDays(window);
  const range = rangeOf([days[0] as string, days[days.length - 1] as string]);
  return useQuery({
    queryKey: qk.tables.timeline(tableId, viewId, range),
    queryFn: ({ signal }) => readTimeline(tableId, viewId, range, signal),
    placeholderData: keepPreviousData,
  });
}
