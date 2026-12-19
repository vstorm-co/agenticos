"use client";

import { useCallback } from "react";
import { useMutation, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { ApiError } from "@/lib/api-client";
import { fieldProblems, getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import { createRecord, deleteRecord, getRecord, updateRecord } from "@/lib/tables-api";
import type { RecordCreate, RecordRead, RecordUpdate } from "@/types/tables";

/** Whether a failed write lost to a stale `expected_revision` (409). */
export function isRevisionConflict(error: unknown): boolean {
  return error instanceof ApiError && error.code === "REVISION_CONFLICT";
}

/** Whether a failed read or write found no record: deleted meanwhile, or no longer reachable. */
export function isRecordGone(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

/**
 * What the server said about one column's value in a refused write, or null
 * when it named no problem with that value.
 */
export function cellProblem(error: unknown, columnId: string): string | null {
  const field = `values.${columnId}`;
  return fieldProblems(error).find((problem) => problem.field === field)?.message ?? null;
}

/** Per record: the tail of its write chain, and the newest revision a write has been answered with. */
interface WriteChains {
  tails: Map<string, Promise<void>>;
  revisions: Map<string, number>;
}

// Keyed by the query client rather than held by each hook, so the record sheet
// and the kanban board - two `useRecordMutation` callers on one page - queue on
// the same chain for the same record. Record ids are unique across tenants, so a
// chain never answers for another organization's record.
const chainsByClient = new WeakMap<QueryClient, WriteChains>();

function chainsFor(client: QueryClient): WriteChains {
  let chains = chainsByClient.get(client);
  if (!chains) {
    chains = { tails: new Map(), revisions: new Map() };
    chainsByClient.set(client, chains);
  }
  return chains;
}

/**
 * The record writes the record-detail sheet and the kanban board make, so
 * conflict handling lives in one place.
 *
 * A stale revision (409) is never toasted here: the caller - a cell, a sheet
 * field, a dragged card - shows it inline with the local edit still visible and
 * a retry/discard action, per the acceptance criterion that a refused write
 * must not lose what the user typed or dragged. Every other failure toasts,
 * the same as any other mutation in this codebase.
 *
 * `commit` is how a surface writes a record's values; `create` adds one - the
 * Add record form and the grid's new-record line - and `remove` deletes one.
 * `fetchRecord` reads one record fresh, for "reload and reapply".
 */
export function useRecordMutation(tableId: string) {
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();

  const invalidate = useCallback(async () => {
    // Every records query any view or lane fetched, and nothing else: a record
    // write changes neither the table, nor its views, nor its schema versions.
    const queryKey = qk.tables.recordsAll(tableId);
    await queryClient.cancelQueries({ queryKey });
    await queryClient.invalidateQueries({ queryKey });
  }, [queryClient, tableId]);
  // A new record, or a changed cell an agent column reads, can start that column's
  // fill on the server; its status stopped polling when the last fill ended.
  const written = useCallback(
    () =>
      Promise.all([
        invalidate(),
        queryClient.invalidateQueries({ queryKey: qk.tables.fills(tableId) }),
      ]),
    [invalidate, queryClient, tableId],
  );

  const create = useMutation({
    mutationFn: (data: RecordCreate) => createRecord(tableId, data),
    onSuccess: () => written(),
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  // A failed update is toasted by `commit`, which knows whether its caller
  // shows a refused value beside the cell instead.
  const update = useMutation({
    mutationFn: ({ recordId, data }: { recordId: string; data: RecordUpdate }) =>
      updateRecord(tableId, recordId, data),
    // The record page's activity reads the record's history, which this write added to.
    onSuccess: (_written, { recordId }) =>
      Promise.all([
        written(),
        queryClient.invalidateQueries({ queryKey: qk.tables.revisions(tableId, recordId) }),
      ]),
  });

  const remove = useMutation({
    mutationFn: ({ recordId, expectedRevision }: { recordId: string; expectedRevision: number }) =>
      deleteRecord(tableId, recordId, expectedRevision),
    onSuccess: () => invalidate(),
    onError: (error) => {
      if (!isRevisionConflict(error)) toast.error(getErrorMessage(error, tErrors));
    },
  });

  const { mutateAsync } = update;

  /**
   * Write `values` to one record, after every earlier `commit` to the same
   * record has settled, against the newest revision known for it.
   *
   * Two writes to one record started within one round trip - a text field
   * committing on blur as the click that caused the blur commits a switch - would
   * otherwise both carry the revision the caller last saw, and the server refuses
   * whichever lands second against the user's own first write. Chaining makes
   * the second wait for the first and take its answer's revision. The returned
   * promise is this call's own result: a caller handles success and conflict on
   * it, never through `mutate` callbacks, which TanStack drops for every call a
   * later one on the same observer supersedes.
   *
   * Every refusal but a conflict is toasted, unless `inline` says the caller
   * shows a problem the server named with one of the written values beside its
   * field - see `cellProblem`. `draftedByRunId` names the caller's agent run
   * whose suggestion the values accept, so the record's history says so.
   */
  const commit = useCallback(
    (
      record: Pick<RecordRead, "id" | "revision">,
      values: RecordUpdate["values"],
      options: { inline?: boolean; draftedByRunId?: string } = {},
    ) => {
      const { tails, revisions } = chainsFor(queryClient);
      const previous = tails.get(record.id) ?? Promise.resolve();
      const result = previous.then(async () => {
        // Revisions only grow, so the larger of the caller's and our own last
        // answer is the newest either has seen.
        const known = revisions.get(record.id) ?? record.revision;
        const updated = await mutateAsync({
          recordId: record.id,
          data: {
            expected_revision: Math.max(known, record.revision),
            values,
            ...(options.draftedByRunId ? { drafted_by_run_id: options.draftedByRunId } : {}),
          },
        });
        revisions.set(record.id, updated.revision);
        return updated;
      });
      result.catch((error: unknown) => {
        if (isRevisionConflict(error)) return;
        const shown =
          options.inline === true &&
          Object.keys(values).some((columnId) => cellProblem(error, columnId) !== null);
        if (!shown) toast.error(getErrorMessage(error, tErrors));
      });
      // A refused write must not wedge every later write to the same record.
      const tail = result.then(
        () => undefined,
        () => undefined,
      );
      tails.set(record.id, tail);
      void tail.then(() => {
        if (tails.get(record.id) === tail) tails.delete(record.id);
      });
      return result;
    },
    [mutateAsync, queryClient, tErrors],
  );

  /** One record as the server holds it now, through the query cache rather than around it. */
  const fetchRecord = useCallback(
    (recordId: string) =>
      queryClient.fetchQuery({
        queryKey: qk.tables.record(tableId, recordId),
        queryFn: () => getRecord(tableId, recordId),
        staleTime: 0,
      }),
    [queryClient, tableId],
  );

  // Comparison reads belong to one conflict generation. Sharing an in-flight
  // query could attach a new refusal to the previous refusal's older snapshot.
  const readForComparison = useCallback(
    (recordId: string) => getRecord(tableId, recordId),
    [tableId],
  );

  return { create, update, remove, commit, fetchRecord, readForComparison, invalidate };
}
