"use client";

import {
  queryOptions,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { qk } from "@/lib/query-keys";
import {
  acceptCell,
  getFillStatus,
  listCellsToReview,
  startFill,
  stopFill,
} from "@/lib/tables-api";
import type { RecordRead } from "@/types/tables";
import type { FillMode, FillStatus } from "@/types/tables";

/** How often a running fill is read again: a cell takes an agent run, seconds at least. */
const FILL_POLL_MS = 3_000;

/** How many cells a fill has written so far, whatever came of them. */
function settled(status: FillStatus | undefined): number {
  const fill = status?.fill;
  return fill ? fill.filled + fill.review + fill.failed + fill.skipped : 0;
}

/**
 * An agent column's latest fill, read again every few seconds while it runs.
 * Each reading that finds more cells written refreshes the table's records, so
 * the grid shows them as they land rather than when the person reloads.
 */
export function useColumnFill(tableId: string, columnId: string) {
  return useQuery(fillQuery(tableId, columnId));
}

/** The query itself, for a grid that reads several columns' fills at once. */
export function fillQuery(tableId: string, columnId: string) {
  return queryOptions({
    queryKey: qk.tables.fill(tableId, columnId),
    queryFn: async ({ client: queryClient }) => {
      const before = queryClient.getQueryData<FillStatus>(qk.tables.fill(tableId, columnId));
      const status = await getFillStatus(tableId, columnId);
      if (before !== undefined && settled(status) !== settled(before)) {
        void queryClient.invalidateQueries({ queryKey: qk.tables.recordsAll(tableId) });
      }
      return status;
    },
    refetchInterval: (query) =>
      query.state.data?.fill?.state === "running" ? FILL_POLL_MS : false,
  });
}

/** What filling the column now would take and cost; a dry run, which writes nothing. */
export function useFillEstimate(tableId: string, columnId: string, mode: FillMode, enabled = true) {
  return useQuery({
    queryKey: qk.tables.fillEstimate(tableId, columnId, mode),
    queryFn: async () => (await startFill(tableId, columnId, { dry_run: true, ...mode })).estimate,
    enabled,
  });
}

/** Start filling a column, or stop it: each answer is the column's fill as it now stands. */
export function useFillControls(tableId: string, columnId: string) {
  const queryClient = useQueryClient();
  const settle = (status: FillStatus) =>
    queryClient.setQueryData(qk.tables.fill(tableId, columnId), status);
  const start = useMutation({
    mutationFn: (mode: FillMode) => startFill(tableId, columnId, mode),
    onSuccess: (outcome) => {
      if (outcome.fill) settle({ fill: outcome.fill });
    },
  });
  const stop = useMutation({
    mutationFn: () => stopFill(tableId, columnId),
    onSuccess: (fill) => settle({ fill }),
  });
  return { start, stop };
}

/**
 * The cells of an agent column waiting on a person, a page at a time, and keeping
 * one as it is. Keeping one refreshes the table's records, the list among them.
 */
export function useCellsToReview(tableId: string, columnId: string | null) {
  const queryClient = useQueryClient();
  const query = useInfiniteQuery({
    queryKey: qk.tables.cellsToReview(tableId, columnId ?? ""),
    queryFn: ({ pageParam }) => listCellsToReview(tableId, columnId as string, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.has_more ? last.skip + last.items.length : undefined),
    enabled: columnId !== null,
  });
  const accept = useMutation({
    mutationFn: (record: Pick<RecordRead, "id" | "revision" | "cell_meta">) =>
      acceptCell(
        tableId,
        columnId as string,
        record.id,
        record.revision,
        record.cell_meta?.[columnId as string]?.run_id ?? null,
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: qk.tables.recordsAll(tableId) }),
  });
  return {
    records: query.data?.pages.flatMap((page) => page.items) ?? [],
    hasMore: query.hasNextPage,
    loadMore: () => void query.fetchNextPage(),
    isLoading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
    accept,
  };
}
