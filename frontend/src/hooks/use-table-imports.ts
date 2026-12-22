"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { listImports, stopImport, uploadImportPart } from "@/lib/tables-api";
import type { TableImport, TableImports } from "@/types/tables";

/** How often an import still uploading or running is read again. */
const IMPORT_POLL_MS = 2_000;
/** How many times one part is sent before the upload gives up on it. */
const PART_ATTEMPTS = 4;
/** The wait before a part's second attempt; each later one waits twice as long. */
const RETRY_MS = 1_000;

export const unfinished = (item: TableImport) =>
  item.state === "uploading" || item.state === "running";

/** How many rows the table's imports have written, for noticing that more landed. */
const written = (data: TableImports) =>
  data.imports.reduce((sum, item) => sum + item.created + item.updated, 0);

/**
 * A table's latest background imports and how many more records it holds, read
 * again every two seconds while one uploads or runs. A reading that finds more
 * rows written refreshes the table's records, so they appear as they land.
 */
export function useTableImports(tableId: string, enabled = true) {
  const queryClient = useQueryClient();
  return useQuery({
    queryKey: qk.tables.imports(tableId),
    queryFn: async () => {
      const before = queryClient.getQueryData<TableImports>(qk.tables.imports(tableId));
      const data = await listImports(tableId);
      if (before !== undefined && written(data) !== written(before)) {
        void queryClient.invalidateQueries({ queryKey: qk.tables.recordsAll(tableId) });
        // Imported records can start an agent column's fill.
        void queryClient.invalidateQueries({ queryKey: qk.tables.fills(tableId) });
      }
      return data;
    },
    enabled,
    refetchInterval: (query) =>
      query.state.data?.imports.some(unfinished) ? IMPORT_POLL_MS : false,
  });
}

/** Stop an import; the answer is the import as it now stands. */
export function useStopImport(tableId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (importId: string) => stopImport(tableId, importId),
    onSettled: () => queryClient.invalidateQueries({ queryKey: qk.tables.imports(tableId) }),
  });
}

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** A refusal sending the part again cannot change: the request itself is wrong. */
const final = (error: unknown) =>
  error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 429;

/**
 * Send the parts of `file` the import has not received, in order, each tried a
 * few times with a growing wait, so a dropped connection or a busy server costs
 * a retry rather than the upload; a refusal is final. Stops once the server says
 * the import no longer uploads - it started, or somebody stopped it. `onSent`
 * hears the bytes the server holds.
 */
export async function sendParts(
  tableId: string,
  started: TableImport,
  file: Blob,
  onSent: (received: number) => void,
): Promise<TableImport> {
  let read = started;
  while (read.state === "uploading" && read.received_bytes < read.size_bytes) {
    const index = Math.floor(read.received_bytes / read.part_bytes);
    const from = index * read.part_bytes;
    const part = file.slice(from, Math.min(from + read.part_bytes, read.size_bytes));
    for (let attempt = 1; ; attempt++) {
      try {
        read = await uploadImportPart(tableId, read.id, index, part);
        break;
      } catch (error) {
        if (attempt >= PART_ATTEMPTS || final(error)) throw error;
        await pause(RETRY_MS * 2 ** (attempt - 1));
      }
    }
    onSent(read.received_bytes);
  }
  return read;
}
