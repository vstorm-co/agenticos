"use client";

import { useCallback } from "react";
import { useMutation, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";

import {
  getHousekeepingSettings,
  updateHousekeepingSettings,
  type HousekeepingSettings,
  type HousekeepingSettingsUpdate,
} from "@/lib/housekeeping-api";
import { qk } from "@/lib/query-keys";

interface UseHousekeepingSettingsResult {
  settings: HousekeepingSettings | undefined;
  isLoading: boolean;
  error: Error | null;
  refetch: UseQueryResult<HousekeepingSettings>["refetch"];
  isSaving: boolean;
  save: (update: HousekeepingSettingsUpdate) => Promise<void>;
}

/**
 * The active organization's housekeeping thresholds, read and written.
 *
 * The endpoint answers for the organization the request is stamped with, so
 * the caller renders this only where `orgId` is that organization.
 */
export function useHousekeepingSettings(orgId: string): UseHousekeepingSettingsResult {
  const queryClient = useQueryClient();
  const queryKey = qk.organizations.housekeeping(orgId);

  const { data, isLoading, error, refetch } = useQuery({
    queryKey,
    queryFn: getHousekeepingSettings,
  });

  const mutation = useMutation({
    mutationFn: updateHousekeepingSettings,
    onSuccess: (settings) => {
      queryClient.setQueryData<HousekeepingSettings>(queryKey, settings);
      void queryClient.invalidateQueries({ queryKey: qk.housekeeping.all(orgId) });
    },
  });

  const save = useCallback(
    async (update: HousekeepingSettingsUpdate) => {
      await mutation.mutateAsync(update);
    },
    [mutation],
  );

  return { settings: data, isLoading, error, refetch, isSaving: mutation.isPending, save };
}
