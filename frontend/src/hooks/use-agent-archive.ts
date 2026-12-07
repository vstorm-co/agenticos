"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import type { ArchiveImpact, ArchiveStopList, ArchiveStopOutcome } from "@/types/agent-archive";

/**
 * What archiving this agent would turn off, read while its confirmation is open.
 * Never cached: a routine set up a minute ago belongs in the list.
 */
export function useArchiveImpact(agentId: string | null) {
  const { data, isFetching, error } = useQuery({
    queryKey: qk.agents.archiveImpact(agentId ?? ""),
    queryFn: () => apiClient.get<ArchiveImpact>(`/agents/${agentId}/archive-impact`),
    enabled: !!agentId,
    staleTime: 0,
  });
  return {
    impact: data ?? null,
    /** A current answer is in hand: not a cached one being re-read, not a failure. */
    current: data !== undefined && !isFetching && error === null,
    failed: error !== null,
  };
}

/**
 * What the agent's archive turned off and is still off, with the way to turn it
 * back on. Each item answers for itself; the card reports what was refused.
 */
export function useArchiveStops(agentId: string, enabled: boolean) {
  const queryClient = useQueryClient();
  const t = useTranslations("agents.archiveStops");
  const tErrors = useTranslations("errors");
  const { data } = useQuery({
    queryKey: qk.agents.archiveStops(agentId),
    queryFn: () => apiClient.get<ArchiveStopList>(`/agents/${agentId}/archive-stops`),
    enabled,
  });
  const turnOn = useMutation({
    mutationFn: (ids: string[] | null) =>
      apiClient.post<{ items: ArchiveStopOutcome[] }>(`/agents/${agentId}/archive-stops/enable`, {
        ids,
      }),
    onSuccess: async ({ items }) => {
      await Promise.all(
        [
          qk.agents.archiveStops(agentId),
          qk.triggers.all(),
          qk.watches.mine(),
          qk.evalSuites.all(),
          qk.exposures.all(),
          qk.embeds.all(),
        ].map((queryKey) => queryClient.invalidateQueries({ queryKey })),
      );
      const refused = items.filter((item) => !item.enabled).length;
      if (refused > 0) toast.warning(t("someRefused", { count: refused }));
      else toast.success(t("turnedOn"));
    },
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
  });
  return {
    stops: data?.items ?? [],
    othersWatches: data?.others_watches ?? 0,
    hiddenTasks: data?.hidden_tasks ?? 0,
    turnOn,
  };
}
