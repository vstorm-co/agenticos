"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import {
  createWatch,
  deleteWatch,
  listWatchPresets,
  listWatches,
  listWatchesOfOthers,
  updateWatch,
  type OthersWatch,
  type Watch,
  type WatchChanges,
  type WatchDraft,
  type WatchPreset,
} from "@/lib/watches-api";

/**
 * The person's watches over their own connections, and the three ways to change
 * them (#2301). Every change refetches the list, which also says why a watch that
 * is on is not being read.
 */
export function useWatches({ enabled = true }: { enabled?: boolean } = {}) {
  const client = useQueryClient();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.watches.mine(),
    queryFn: listWatches,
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

  return {
    watches: data ?? ([] as Watch[]),
    isLoading,
    error,
    refetch,
    create: create.mutateAsync,
    update: update.mutateAsync,
    remove: remove.mutateAsync,
  };
}

/** Everybody else's watches in the organization, to look at and not to change. */
export function useWatchesOfOthers({ enabled }: { enabled: boolean }) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.watches.others(),
    queryFn: listWatchesOfOthers,
    enabled,
  });
  return { watches: data ?? ([] as OthersWatch[]), isLoading, error, refetch };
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
