"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { rangeOf } from "@/lib/calendar-dates";
import { qk } from "@/lib/query-keys";
import { readCalendar, type WorkingQuery } from "@/lib/table-views-api";

/**
 * One calendar view's records and layers over the days on screen. The previous
 * range stays on screen while the next loads, so stepping a month never blanks it.
 * `working`, when given, replaces the view's saved filters and search.
 */
export function useTableCalendar(
  tableId: string,
  viewId: string | null,
  days: string[],
  working?: WorkingQuery,
) {
  const range = rangeOf(days);
  return useQuery({
    queryKey: qk.tables.calendar(tableId, viewId ?? "", range, working ?? null),
    queryFn: ({ signal }) => readCalendar(tableId, viewId as string, range, signal, working),
    enabled: viewId !== null,
    placeholderData: keepPreviousData,
  });
}
