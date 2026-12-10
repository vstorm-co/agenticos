"use client";

import { useCallback, useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import {
  archiveTable,
  createTable,
  getRecord,
  getTable,
  listTables,
  listAllTables,
  listTablePins,
  listTableTemplates,
  replaceTablePins,
  unarchiveTable,
  updateSchema,
  updateTable,
  type TableListQuery,
} from "@/lib/tables-api";
import { MAX_TABLE_PINS } from "@/types/tables";
import type { SchemaUpdate, TableCreate, TablePins, TableUpdate } from "@/types/tables";

/**
 * The tables catalog: searched and paged on the server, like `useSkills`.
 *
 * An organization's tables grow without bound, so the client never assumes it
 * holds them all - `total` is the count before paging.
 */
export function useTables(query: TableListQuery = {}) {
  const t = useTranslations("pages.tables");
  const queryClient = useQueryClient();
  const normalized: Required<TableListQuery> = {
    search: query.search ?? "",
    includeArchived: query.includeArchived ?? false,
    sort: query.sort ?? "name",
    scope: query.scope ?? null,
    skip: query.skip ?? 0,
    limit: query.limit ?? 50,
  };

  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: qk.tables.list(normalized),
    queryFn: () => listTables(normalized),
    placeholderData: (previous) => previous,
  });

  const invalidateLists = useCallback(async () => {
    await queryClient.cancelQueries({ queryKey: qk.tables.lists() });
    await queryClient.invalidateQueries({ queryKey: qk.tables.lists() });
  }, [queryClient]);

  // No `onError`: a create can fail on a taken name, which the dialog still on
  // screen shows beside the input, the same reason `useSkills.create` has none.
  const create = useMutation({
    mutationFn: (data: TableCreate) => createTable(data),
    onSuccess: async (table) => {
      await invalidateLists();
      toast.success(t("created", { name: table.name }));
    },
  });

  return {
    tables: data?.items ?? [],
    total: data?.total ?? 0,
    scopes: data?.scopes ?? null,
    isLoading,
    isFetching,
    error,
    refetch,
    create,
  };
}

/** What each table template makes. They change only with a release. */
export function useTableTemplates() {
  const { data, error } = useQuery({
    queryKey: qk.tables.templates(),
    queryFn: listTableTemplates,
    staleTime: Infinity,
  });
  return { templates: data?.items ?? [], error };
}

/**
 * The caller's pinned tables, in their order, and the one write that replaces them.
 * Pinning appends; unpinning drops one; the rest keep their places.
 */
export function useTablePins() {
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: qk.tables.pins(),
    queryFn: listTablePins,
  });
  const pinned = useMemo(() => data?.items ?? [], [data]);
  // The write replaces the whole list, so each change is applied to the list as
  // the previous one left it: one at a time, in the order clicked, reading the
  // cache when its turn comes rather than when it was clicked. Unpinning A and
  // then B before either lands removes both instead of B's write restoring A.
  const replace = useMutation({
    mutationFn: (edit: (ids: string[]) => string[]) =>
      replaceTablePins(
        edit(
          (queryClient.getQueryData<TablePins>(qk.tables.pins())?.items ?? []).map(
            (table) => table.id,
          ),
        ),
      ),
    scope: { id: "table-pins" },
    onSuccess: (next) => queryClient.setQueryData(qk.tables.pins(), next),
    onError: (failure) => toast.error(getErrorMessage(failure, tErrors)),
  });
  const ids = pinned.map((table) => table.id);
  return {
    pinned,
    isLoading,
    error,
    isPinned: (tableId: string) => ids.includes(tableId),
    pin: (tableId: string) =>
      replace.mutate((current) => [...current.filter((id) => id !== tableId), tableId]),
    unpin: (tableId: string) => replace.mutate((current) => current.filter((id) => id !== tableId)),
    isFull: ids.length >= MAX_TABLE_PINS,
    isSaving: replace.isPending,
  };
}

/** Complete catalog used where a partial page would misclassify valid references. */
export function useAllTables(enabled = true) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.tables.catalog(),
    queryFn: listAllTables,
    enabled,
  });
  return { tables: data ?? [], isLoading, error, refetch };
}

/** One table, with the columns of its current schema. */
export function useTable(tableId: string | null) {
  const tErrors = useTranslations("errors");
  const t = useTranslations("pages.tables");
  const queryClient = useQueryClient();

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.tables.detail(tableId ?? ""),
    queryFn: () => getTable(tableId as string),
    enabled: !!tableId,
  });

  /**
   * Refetch this table and the catalog pages listing it - after a rename, an
   * archive or a restore, or after its sharing changed. Not its records or
   * views: none of those changes them.
   */
  const invalidate = useCallback(async () => {
    if (!tableId) return;
    const detail = { queryKey: qk.tables.detail(tableId), exact: true };
    await queryClient.cancelQueries(detail);
    await queryClient.invalidateQueries(detail);
    await queryClient.invalidateQueries({ queryKey: qk.tables.lists() });
  }, [queryClient, tableId]);

  const update = useMutation({
    mutationFn: (changes: TableUpdate) => updateTable(tableId as string, changes),
    onSuccess: async () => {
      await invalidate();
      toast.success(t("saved"));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  // No toasts: the renamed title is the confirmation, and a refused name is
  // shown under the field that holds it.
  const rename = useMutation({
    mutationFn: (name: string) => updateTable(tableId as string, { name }),
    onSuccess: invalidate,
  });

  // No `onError`: the schema editor dialog itself shows the failure - field by
  // field when the server named one, or as a dialog-level message (a schema-
  // version conflict, a dependent view or workflow) when it named none - not a
  // toast.
  const changeSchema = useMutation({
    mutationFn: (data: SchemaUpdate) => updateSchema(tableId as string, data),
    onSuccess: async () => {
      // Everything under the table, not only the table itself: its records and
      // saved views are read through the new columns, and it has a new schema
      // version. Plus the catalog pages listing it.
      await queryClient.invalidateQueries({ queryKey: qk.tables.detail(tableId ?? "") });
      await queryClient.invalidateQueries({ queryKey: qk.tables.lists() });
      toast.success(t("schemaSaved"));
    },
  });

  // No `onError`: the confirm dialog shows the refusal in place - what still uses
  // the table, when that is why - rather than a toast behind it.
  const archive = useMutation({
    mutationFn: () => archiveTable(tableId as string),
    onSuccess: async () => {
      await invalidate();
      toast.success(t("archived"));
    },
  });

  const unarchive = useMutation({
    mutationFn: () => unarchiveTable(tableId as string),
    onSuccess: async () => {
      await invalidate();
      toast.success(t("restored"));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });

  return {
    table: data,
    isLoading,
    error,
    refetch,
    update,
    rename,
    changeSchema,
    archive,
    unarchive,
    invalidate,
  };
}

/**
 * One record, read-only - what a record a tool call names currently holds.
 * Disabled until both ids are known.
 */
export function useTableRecord(tableId: string | null, recordId: string | null) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.tables.record(tableId ?? "", recordId ?? ""),
    queryFn: () => getRecord(tableId as string, recordId as string),
    enabled: !!tableId && !!recordId,
  });
  return { record: data, isLoading, error, refetch };
}
