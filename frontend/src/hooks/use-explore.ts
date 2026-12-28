"use client";

import { useQuery } from "@tanstack/react-query";
import { useAgents } from "./use-agents";
import { usePermissions } from "./use-permissions";
import { useQuickAccess } from "./use-quick-access";
import { Perm } from "@/types/permissions";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { Artifact, ArtifactList } from "@/types/artifact";
import { catalogItems } from "@/lib/explore";

async function allApps(signal: AbortSignal): Promise<Artifact[]> {
  const items: Artifact[] = [];
  for (;;) {
    const page = await apiClient.get<ArtifactList>(`/apps?skip=${items.length}&limit=100`, {
      signal,
    });
    items.push(...page.items);
    if (!page.items.length || items.length >= page.total) return items;
  }
}

export function useExplore(onlyPinned = false) {
  const shortcuts = useQuickAccess();
  const { can, isLoading, error, refetch } = usePermissions();
  const { scope, pinned } = shortcuts;
  const agentsEnabled =
    !!scope &&
    can(Perm.agentsView) &&
    (!onlyPinned || pinned.some((key) => key.startsWith("agent:")));
  const appsEnabled =
    !!scope &&
    can(Perm.artifactsView) &&
    (!onlyPinned || pinned.some((key) => key.startsWith("app:")));
  const agents = useAgents({ enabled: agentsEnabled });
  const apps = useQuery({
    queryKey: qk.artifacts.explore(scope),
    queryFn: ({ signal }) => allApps(signal),
    enabled: appsEnabled,
  });
  const items = catalogItems(
    agentsEnabled && !agents.error ? agents.agents : [],
    appsEnabled && !apps.error ? (apps.data ?? []) : [],
  );
  return {
    items,
    shortcuts,
    loading: isLoading || (agentsEnabled && agents.isLoading) || (appsEnabled && apps.isLoading),
    error: error || (agentsEnabled && agents.error) || (appsEnabled && apps.error),
    retry: () => {
      if (error) void refetch();
      if (agentsEnabled) void agents.refetch();
      if (appsEnabled) void apps.refetch();
    },
  };
}
