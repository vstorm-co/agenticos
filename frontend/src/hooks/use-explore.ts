"use client";

import { useQuery } from "@tanstack/react-query";
import { useAgents } from "./use-agents";
import { usePermissions } from "./use-permissions";
import { useQuickAccess } from "./use-quick-access";
import { Perm, type Permission } from "@/types/permissions";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { catalogItems, type CatalogKind } from "@/lib/explore";
import { listProjects } from "@/lib/projects-api";
import { listTables } from "@/lib/tables-api";
import type { ArtifactList } from "@/types/artifact";

/** Every page of a list, so a pin never disappears behind the first one. */
async function every<T>(read: (skip: number) => Promise<{ items: T[]; total: number }>) {
  const items: T[] = [];
  for (;;) {
    const page = await read(items.length);
    items.push(...page.items);
    if (!page.items.length || items.length >= page.total) return items;
  }
}

/** What the person can open, or only what they pinned: the sidebar reads just the kinds it shows. */
export function useExplore(onlyPinned = false) {
  const shortcuts = useQuickAccess();
  const { can, isLoading, error, refetch } = usePermissions();
  const { scope, pinned } = shortcuts;
  const wants = (kind: CatalogKind, permission: Permission) =>
    !!scope && can(permission) && (!onlyPinned || pinned.some((key) => key.startsWith(`${kind}:`)));
  const agentsEnabled = wants("agent", Perm.agentsView);
  const agents = useAgents({ enabled: agentsEnabled });
  const apps = useQuery({
    queryKey: qk.artifacts.explore(scope),
    queryFn: ({ signal }) =>
      every((skip) => apiClient.get<ArtifactList>(`/apps?skip=${skip}&limit=100`, { signal })),
    enabled: wants("app", Perm.artifactsView),
  });
  const projects = useQuery({
    queryKey: qk.projects.explore(scope),
    queryFn: () => every((skip) => listProjects({ search: "", skip, limit: 100 })),
    enabled: wants("project", Perm.projectsView),
  });
  const tables = useQuery({
    queryKey: qk.tables.explore(scope),
    queryFn: () => every((skip) => listTables({ skip, limit: 100, previews: !onlyPinned })),
    enabled: wants("table", Perm.tablesView),
  });
  const lists = [apps, projects, tables];
  return {
    items: catalogItems(
      agentsEnabled && !agents.error ? agents.agents : [],
      apps.error ? [] : (apps.data ?? []),
      projects.error ? [] : (projects.data ?? []),
      tables.error ? [] : (tables.data ?? []),
    ),
    shortcuts,
    loading:
      isLoading || (agentsEnabled && agents.isLoading) || lists.some((list) => list.isLoading),
    error:
      error || (agentsEnabled && agents.error) || (lists.find((list) => list.error)?.error ?? null),
    retry: () => {
      if (error) void refetch();
      if (agentsEnabled) void agents.refetch();
      for (const list of lists) if (list.error || list.data) void list.refetch();
    },
  };
}
