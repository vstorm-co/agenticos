"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { qk } from "@/lib/query-keys";
import { completeSprint, readSprint } from "@/lib/table-views-api";
import type { SprintComplete } from "@/types/tables";

/** Today in the reader's own calendar, as the sprint summary counts its days. */
export function localToday(now = new Date()): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

function readerTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

/** Where a sprint board's running sprint stands today, for the reader. */
export function useTableSprint(tableId: string, viewId: string | null, enabled: boolean) {
  const on = localToday();
  return useQuery({
    queryKey: qk.tables.sprint(tableId, viewId ?? "", on),
    queryFn: ({ signal }) => readSprint(tableId, viewId as string, on, readerTimeZone(), signal),
    enabled: enabled && viewId !== null,
  });
}

/** Complete a sprint, then refresh every listing of the table's records. */
export function useCompleteSprint(tableId: string, viewId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (data: SprintComplete) => completeSprint(tableId, viewId, data),
    onSettled: () => client.invalidateQueries({ queryKey: qk.tables.recordsAll(tableId) }),
  });
}
