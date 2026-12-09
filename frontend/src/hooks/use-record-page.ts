"use client";

import { useCallback } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import {
  createRecordComment,
  deleteRecordComment,
  getRecordLinkedFrom,
  listRecordComments,
  listRecordRevisions,
  restoreRecordRevision,
  updateRecordComment,
} from "@/lib/tables-api";
import type {
  RecordCommentCreate,
  RecordCommentUpdate,
  RecordCommentWrite,
  RecordRead,
} from "@/types/tables";

/** The record, its changes and the table's rows: what a restore changes. */
function useRefreshRecord(tableId: string, recordId: string) {
  const queryClient = useQueryClient();
  return useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: qk.tables.record(tableId, recordId) }),
      queryClient.invalidateQueries({ queryKey: qk.tables.recordsAll(tableId) }),
    ]);
  }, [queryClient, tableId, recordId]);
}

/** A record's changes, newest first, and putting an earlier revision back. */
export function useRecordRevisions(tableId: string, recordId: string) {
  const t = useTranslations("pages.tables.record");
  const tErrors = useTranslations("errors");
  const refresh = useRefreshRecord(tableId, recordId);
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.tables.revisions(tableId, recordId),
    queryFn: () => listRecordRevisions(tableId, recordId),
  });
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
    revisions: data?.items ?? [],
    hasMore: data?.has_more ?? false,
    isLoading,
    error,
    refetch,
    restore,
  };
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

/** What links to a record, as far as the reader may see. */
export function useRecordLinkedFrom(tableId: string, recordId: string) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.tables.linkedFrom(tableId, recordId),
    queryFn: () => getRecordLinkedFrom(tableId, recordId),
  });
  return { linkedFrom: data, isLoading, error, refetch };
}
