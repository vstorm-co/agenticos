"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import {
  changeBriefing,
  getBriefingPreferences,
  getYourDay,
  markDayRead,
} from "@/lib/your-day-api";
import { useAuthStore } from "@/stores";
import { useTenantId } from "./use-organizations";

function useScope() {
  const org = useTenantId();
  const person = useAuthStore((s) => s.user?.id);
  const optedOut = useAuthStore((s) => s.user?.proactive_opt_out);
  return { org, person, enabled: Boolean(org && person && !optedOut) };
}

export function useYourDay() {
  const { org, person, enabled } = useScope();
  const client = useQueryClient();
  const errors = useTranslations("errors");
  const queryKey = qk.yourDay.entry(org, person);
  const query = useQuery({
    queryKey,
    queryFn: getYourDay,
    enabled,
    staleTime: 0,
    gcTime: 0,
    refetchOnMount: "always",
  });
  const read = useMutation({
    mutationFn: markDayRead,
    onSettled: () => client.invalidateQueries({ queryKey }),
    onError: (error) => toast.error(getErrorMessage(error, errors)),
  });
  return {
    entry: enabled && !query.isFetching && !query.error ? query.data : null,
    isLoading: enabled && query.isFetching,
    error: enabled ? query.error : null,
    refetch: query.refetch,
    read,
  };
}

export function useBriefingPreferences() {
  const { org, person, enabled } = useScope();
  const client = useQueryClient();
  const errors = useTranslations("errors");
  const queryKey = qk.yourDay.preferences(org, person);
  const query = useQuery({ queryKey, queryFn: getBriefingPreferences, enabled });
  const save = useMutation({
    mutationFn: changeBriefing,
    onSuccess: async (value) => {
      client.setQueryData(queryKey, value);
      await client.invalidateQueries({ queryKey: qk.yourDay.entry(org, person) });
    },
    onError: (error) => toast.error(getErrorMessage(error, errors)),
  });
  return {
    preferences: enabled ? query.data : undefined,
    error: query.error,
    save,
    refetch: query.refetch,
  };
}
