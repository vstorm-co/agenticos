"use client";

import { useCallback } from "react";
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import {
  createRecordComment,
  deleteRecordComment,
  dismissRecordCommentAnswer,
  getRecord,
  getRecordLinkedFrom,
  listRecordCommentAnswers,
  listRecordComments,
  postRecordCommentAnswer,
  listRecordRevisions,
  restoreRecordRevision,
  updateRecordComment,
} from "@/lib/tables-api";
import type {
  RecordCommentCreate,
  RecordCommentUpdate,
  RecordCommentWrite,
  RecordRead,
  RecordRevision,
} from "@/types/tables";

/** The most one read of a record's history answers. */
const SPAN_PAGE = 100;

/** The record, its changes and the table's rows: what a restore changes. */
function useRefreshRecord(tableId: string, recordId: string) {
  const queryClient = useQueryClient();
  return useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: qk.tables.record(tableId, recordId) }),
      queryClient.invalidateQueries({ queryKey: qk.tables.recordsAll(tableId) }),
      // A restored value can start an agent column's fill, as any write can.
      queryClient.invalidateQueries({ queryKey: qk.tables.fills(tableId) }),
    ]);
  }, [queryClient, tableId, recordId]);
}

/**
 * A record's changes, newest first, a page at a time - the older ones read on
 * request - and putting an earlier revision back.
 */
export function useRecordRevisions(tableId: string, recordId: string) {
  const t = useTranslations("pages.tables.record");
  const tErrors = useTranslations("errors");
  const refresh = useRefreshRecord(tableId, recordId);
  const { data, isLoading, error, refetch, fetchNextPage, isFetchingNextPage } = useInfiniteQuery({
    queryKey: qk.tables.revisions(tableId, recordId),
    queryFn: ({ pageParam }) => listRecordRevisions(tableId, recordId, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last, pages) =>
      last.has_more ? pages.reduce((read, page) => read + page.items.length, 0) : undefined,
  });
  const pages = data?.pages ?? [];
  const restore = useMutation({
    mutationFn: ({ revision, expected }: { revision: number; expected: number }) =>
      restoreRecordRevision(tableId, recordId, revision, expected),
    onSuccess: async (record: RecordRead) => {
      await refresh();
      toast.success(t("restored", { revision: record.revision }));
    },
    onError: (failure) => toast.error(getErrorMessage(failure, tErrors)),
  });
  return {
    revisions: pages.flatMap((page) => page.items),
    hasMore: pages.at(-1)?.has_more ?? false,
    loadOlder: () => void fetchNextPage(),
    isLoadingOlder: isFetchingNextPage,
    isLoading,
    error,
    refetch,
    restore,
  };
}

/** The changes `from` to `to` of a record now at revision `current`, or [] when not all are kept. */
async function readRevisionSpan(
  tableId: string,
  recordId: string,
  { from, to }: { from: number; to: number },
  current: number,
): Promise<RecordRevision[]> {
  const read: RecordRevision[] = [];
  // Newest first and one entry a revision, so the span starts this far down.
  let skip = Math.max(0, current - to);
  for (;;) {
    const page = await listRecordRevisions(tableId, recordId, skip, SPAN_PAGE);
    read.push(...page.items.filter((item) => item.revision >= from && item.revision <= to));
    const oldest = page.items.at(-1)?.revision;
    if (oldest === undefined || oldest <= from || !page.has_more) break;
    skip += page.items.length;
  }
  // Without its first change, a later one would pass for what the record held before.
  return read.some((item) => item.revision === from) ? read : [];
}

/** One record a turn wrote: as it is now, and the turn's own changes to it. */
export interface ChangedRecord {
  change: { id: string; from: number; to: number };
  record: RecordRead | undefined;
  revisions: RecordRevision[];
}

/** The records one turn wrote with its changes to each, however many came after them. */
export function useChangedRecords(
  tableId: string,
  changes: { id: string; from: number; to: number }[],
  enabled = true,
): { items: ChangedRecord[]; isLoading: boolean } {
  const records = useQueries({
    queries: changes.map(({ id }) => ({
      queryKey: qk.tables.record(tableId, id),
      queryFn: () => getRecord(tableId, id),
      enabled,
    })),
  });
  const spans = useQueries({
    queries: changes.map(({ id, from, to }, index) => {
      const current = records[index]?.data?.revision;
      return {
        queryKey: [...qk.tables.revisions(tableId, id), from, to, current],
        queryFn: () => readRevisionSpan(tableId, id, { from, to }, current ?? to),
        // A record the span created is told by what it holds now.
        enabled: enabled && current !== undefined && from > 1,
        placeholderData: keepPreviousData,
      };
    }),
  });
  return {
    items: changes.map((change, index) => ({
      change,
      record: records[index]?.data,
      revisions: spans[index]?.data ?? [],
    })),
    isLoading: [...records, ...spans].some((query) => query.isLoading),
  };
}

/**
 * Put several records back as they were before one turn changed them.
 *
 * Each restore names the revision the turn left, so a record somebody changed
 * since is refused rather than overwritten. One after another, so a refusal
 * stops there and says why.
 */
export function useUndoRecordChanges(tableId: string) {
  const t = useTranslations("chat.resultCards");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (changes: { id: string; from: number; to: number }[]) => {
      for (const change of changes)
        await restoreRecordRevision(tableId, change.id, change.from - 1, change.to);
      return changes.length;
    },
    onSuccess: (count) => toast.success(t("record.undone", { count })),
    onError: (failure) => toast.error(getErrorMessage(failure, tErrors)),
    // A refusal half way still leaves the earlier records restored.
    onSettled: () => queryClient.invalidateQueries({ queryKey: qk.tables.detail(tableId) }),
  });
}

/** A record's comments, oldest first, and writing, changing and deleting one. */
export function useRecordComments(tableId: string, recordId: string) {
  const t = useTranslations("pages.tables.record.comments");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const key = qk.tables.comments(tableId, recordId);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: key,
    queryFn: () => listRecordComments(tableId, recordId),
  });
  const invalidate = () => queryClient.invalidateQueries({ queryKey: key });
  // Somebody named who cannot open the table was not told; the writer should know.
  const sayWhoWasNotTold = (written: RecordCommentWrite) => {
    if (written.unreached.length > 0)
      toast.warning(t("unreached", { names: written.unreached.join(", ") }));
  };
  const onError = (failure: unknown) => toast.error(getErrorMessage(failure, tErrors));
  const create = useMutation({
    mutationFn: (comment: RecordCommentCreate) => createRecordComment(tableId, recordId, comment),
    onSuccess: async (written) => {
      sayWhoWasNotTold(written);
      await invalidate();
      if (written.asked)
        await queryClient.invalidateQueries({
          queryKey: qk.tables.commentAnswers(tableId, recordId),
        });
    },
    onError,
  });
  const update = useMutation({
    mutationFn: ({ id, ...comment }: RecordCommentUpdate & { id: string }) =>
      updateRecordComment(tableId, recordId, id, comment),
    onSuccess: async (written) => {
      sayWhoWasNotTold(written);
      await invalidate();
    },
    onError,
  });
  const remove = useMutation({
    mutationFn: (commentId: string) => deleteRecordComment(tableId, recordId, commentId),
    onSuccess: invalidate,
    onError,
  });
  return {
    comments: data?.items ?? [],
    hasMore: data?.has_more ?? false,
    isLoading,
    error,
    refetch,
    create,
    update,
    remove,
  };
}

const ANSWER_POLL_MS = 2000;

/**
 * The answers of agents the reader asked in the record's comments. Each waits for
 * the reader to post it in its thread, as the agent, or to dismiss it; nothing an
 * agent writes reaches the thread by itself. Polled while one is still running.
 */
export function useRecordCommentAnswers(tableId: string, recordId: string) {
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const key = qk.tables.commentAnswers(tableId, recordId);
  const { data, error, refetch } = useQuery({
    queryKey: key,
    queryFn: () => listRecordCommentAnswers(tableId, recordId),
    refetchInterval: (query) =>
      query.state.data?.items.some((answer) =>
        ["queued", "running"].includes(answer.request.status),
      )
        ? ANSWER_POLL_MS
        : false,
  });
  const settled = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: key }),
      queryClient.invalidateQueries({ queryKey: qk.tables.comments(tableId, recordId) }),
    ]);
  const onError = (failure: unknown) => toast.error(getErrorMessage(failure, tErrors));
  const post = useMutation({
    mutationFn: (requestId: string) => postRecordCommentAnswer(tableId, recordId, requestId),
    onSuccess: settled,
    onError,
  });
  const dismiss = useMutation({
    mutationFn: (requestId: string) => dismissRecordCommentAnswer(tableId, recordId, requestId),
    onSuccess: settled,
    onError,
  });
  // The error stays apart from the answers: a failed read is not "nobody answered".
  return { answers: data?.items ?? [], error, refetch, post, dismiss };
}

/** What links to a record, as far as the reader may see. */
export function useRecordLinkedFrom(tableId: string, recordId: string) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.tables.linkedFrom(tableId, recordId),
    queryFn: () => getRecordLinkedFrom(tableId, recordId),
  });
  return { linkedFrom: data, isLoading, error, refetch };
}
