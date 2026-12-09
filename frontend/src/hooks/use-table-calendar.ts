"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { rangeOf } from "@/lib/calendar-dates";
import { qk } from "@/lib/query-keys";
import { readCalendar } from "@/lib/table-views-api";

/**
 * One calendar view's records and layers over the days on screen. The previous
 * range stays on screen while the next loads, so stepping a month never blanks it.
 */
export function useTableCalendar(tableId: string, viewId: string | null, days: string[]) {
  const range = rangeOf(days);
  return useQuery({
    queryKey: qk.tables.calendar(tableId, viewId ?? "", range),
    queryFn: ({ signal }) => readCalendar(tableId, viewId as string, range, signal),
    enabled: viewId !== null,
    placeholderData: keepPreviousData,
  });
}
