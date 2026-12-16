import type { Agent } from "@/types/agents";
import type { Artifact } from "@/types/artifact";
import type { ResourceKey } from "@/hooks/use-quick-access";
import { ROUTES } from "@/lib/constants";

export const isRunnable = (agent: Agent): boolean =>
  (agent.status === "published" && agent.can_run !== false) ||
  (agent.setup_required === true && agent.can_run === true);

export type CatalogItem = {
  key: ResourceKey;
  name: string;
  description: string;
  href: string;
  agent?: Agent;
  departments: string[];
  groups: string[];
  organization: boolean;
};

export function catalogItems(agents: Agent[], apps: Artifact[]): CatalogItem[] {
  const items = new Map<ResourceKey, CatalogItem>();
  for (const agent of agents) {
    if (!isRunnable(agent)) continue;
    const key = `agent:${agent.id}` as const;
    items.set(key, {
      key,
      name: agent.name,
      description: agent.description ?? "",
      href: `${ROUTES.CHAT}?new=workspace&answerer=${agent.id}`,
      agent,
      departments: agent.my_departments ?? [],
      groups: agent.shared_groups ?? [],
      organization: agent.visibility === "org",
    });
  }
  for (const app of apps) {
    if (app.archived_at || !app.current_version) continue;
    const key = `app:${app.id}` as const;
    items.set(key, {
      key,
      name: app.title,
      description: app.environment_name ?? "",
      href: ROUTES.ARTIFACT_DETAIL(app.id),
      departments: app.my_departments ?? [],
      groups: app.shared_groups ?? [],
      organization: app.visibility === "org",
    });
  }
  return [...items.values()];
}

export function matchesSearch(query: string, ...values: (string | null | undefined)[]): boolean {
  const text = query.trim().toLocaleLowerCase();
  return !text || values.some((value) => value?.toLocaleLowerCase().includes(text));
}

export function choices(values: string[]): string[] {
  return [...new Set(values)].sort((a, b) => a.localeCompare(b));
}
