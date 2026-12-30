"use client";

import { useCallback } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { deleteLayout, getLayout, putLayout, type StoredLayout } from "@/lib/dashboard-layout-api";
import type { DashboardView } from "@/lib/dashboard/layouts";
import type { StoredEntry } from "@/lib/dashboard/preference";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";

interface UseDashboardLayoutResult {
  /** The saved arrangement, or `null` when none is saved (use the default). */
  storedEntries: StoredEntry[] | null;
  isLoading: boolean;
  error: Error | null;
  refetch: () => void;
  save: (entries: StoredEntry[]) => Promise<void>;
  reset: () => Promise<void>;
}

/** One view's arrangement as a query, for the page to ask before the view opens. */
export function dashboardLayoutQuery(orgId: string | null, view: DashboardView) {
  return {
    queryKey: qk.dashboard.layout(orgId ?? "current", view),
    queryFn: () => getLayout(view),
  };
}

/**
 * The caller's saved arrangement of one dashboard view in the active organization.
 *
 * `null` means no preference, which the page turns into the audience default -
 * distinct from an empty arrangement (`[]`), which is a person who has hidden
 * every card. Both mutations write the query cache directly, so the page
 * re-renders from the new arrangement without a refetch round-trip.
 */
export function useDashboardLayout(view: DashboardView): UseDashboardLayoutResult {
  const queryClient = useQueryClient();
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const query = dashboardLayoutQuery(activeOrgId, view);
  const { queryKey } = query;

  const { data, isLoading, error, refetch } = useQuery(query);

  const saveMutation = useMutation({
    // Snapshot the key when the mutation starts, not when onSuccess runs: save,
    // then switch organization before the PUT resolves, and reading `queryKey`
    // in onSuccess would write org A's layout under org B's key.
    mutationFn: async (entries: StoredEntry[]) => ({
      key: queryKey,
      layout: await putLayout(view, entries),
    }),
    onSuccess: ({ key, layout }) => queryClient.setQueryData<StoredLayout | null>(key, layout),
  });

  const resetMutation = useMutation({
    // Snapshot the key at mutate time, same as the save above: reset, then switch
    // organization before the DELETE resolves, and reading `queryKey` in onSuccess
    // would write null under org B's key, dropping org B's saved arrangement.
    mutationFn: async () => {
      const key = queryKey;
      await deleteLayout(view);
      return key;
    },
    onSuccess: (key) => queryClient.setQueryData<StoredLayout | null>(key, null),
  });

  const save = useCallback(
    async (entries: StoredEntry[]) => {
      await saveMutation.mutateAsync(entries);
    },
    [saveMutation],
  );

  const reset = useCallback(async () => {
    await resetMutation.mutateAsync();
  }, [resetMutation]);

  return {
    storedEntries: data ? data.entries : null,
    isLoading,
    error,
    refetch: () => {
      void refetch();
    },
    save,
    reset,
  };
}
