"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import {
  archiveWatch,
  createWatch,
  deleteWatch,
  listWatchPresets,
  listWatches,
  unarchiveWatch,
  updateWatch,
  type Watch,
  type WatchChanges,
  type WatchDraft,
  type WatchPreset,
} from "@/lib/watches-api";

/**
 * The person's watches over their own connections, and the ways to change them
 * (#2301). Every change refetches the list, which also says why a watch that is on
 * is not being read. Archived watches are left out unless `includeArchived` asks.
 */
export function useWatches({
  includeArchived = false,
  enabled = true,
}: { includeArchived?: boolean; enabled?: boolean } = {}) {
  const client = useQueryClient();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: includeArchived ? qk.watches.mineWithArchived() : qk.watches.mine(),
    queryFn: () => listWatches(includeArchived),
    enabled,
  });
  const settle = { onSettled: () => client.invalidateQueries({ queryKey: qk.watches.mine() }) };
  const create = useMutation({ mutationFn: (draft: WatchDraft) => createWatch(draft), ...settle });
  const update = useMutation({
    mutationFn: ({ id, changes }: { id: string; changes: WatchChanges }) =>
      updateWatch(id, changes),
    ...settle,
  });
  const remove = useMutation({ mutationFn: (id: string) => deleteWatch(id), ...settle });
  const archive = useMutation({ mutationFn: (id: string) => archiveWatch(id), ...settle });
  const unarchive = useMutation({ mutationFn: (id: string) => unarchiveWatch(id), ...settle });

  return {
    watches: data ?? ([] as Watch[]),
    isLoading,
    error,
    refetch,
    create: create.mutateAsync,
    update: update.mutateAsync,
    remove: remove.mutateAsync,
    archive: archive.mutateAsync,
    unarchive: unarchive.mutateAsync,
  };
}

/** The ready-made watches, by the catalog server each is for. They change with a deploy. */
export function useWatchPresets() {
  const { data } = useQuery({
    queryKey: qk.watches.presets(),
    queryFn: listWatchPresets,
    staleTime: Infinity,
  });
  return data ?? ([] as WatchPreset[]);
}

export interface WatchConnection {
  products?: string[];
  id: string;
  name: string;
  label: string | null;
  catalog_key: string | null;
}

export function useWatchConnections() {
  const query = useQuery({
    queryKey: qk.watches.connections(),
    queryFn: () => apiClient.get<WatchConnection[]>("/me/watches/connections"),
  });
  return { connections: query.data ?? [], error: query.error, isLoading: query.isLoading };
}
