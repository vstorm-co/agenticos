import type { Agent } from "@/types/agents";
import type { Artifact } from "@/types/artifact";
import type { Project } from "@/types/projects";
import type { TableListItem } from "@/types/tables";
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
  /** What the item is; its own page's card draws it. */
  agent?: Agent;
  app?: Artifact;
  project?: Project;
  table?: TableListItem;
  departments: string[];
  groups: string[];
  organization: boolean;
};

export const CATALOG_KINDS = ["agent", "app", "project", "table"] as const;
export type CatalogKind = (typeof CATALOG_KINDS)[number];
export const kindOf = (item: CatalogItem) => item.key.split(":", 1)[0] as CatalogKind;

export function catalogItems(
  agents: Agent[],
  apps: Artifact[],
  projects: Project[] = [],
  tables: TableListItem[] = [],
): CatalogItem[] {
  const items = new Map<ResourceKey, CatalogItem>();
  for (const agent of agents) {
    if (!isRunnable(agent)) continue;
    const key = `agent:${agent.id}` as const;
    items.set(key, {
      key,
      name: agent.name,
      description: agent.description ?? "",
      href: `${ROUTES.CHAT}?with=${agent.id}`,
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
      app,
      departments: app.my_departments ?? [],
      groups: app.shared_groups ?? [],
      organization: app.visibility === "org",
    });
  }
  for (const project of projects) {
    const key = `project:${project.id}` as const;
    items.set(key, {
      key,
      name: project.name,
      description: project.description ?? "",
      href: ROUTES.PROJECT_DETAIL(project.id),
      project,
      departments: [],
      groups: project.shared_groups,
      organization: project.visibility === "org",
    });
  }
  for (const table of tables) {
    if (table.archived_at) continue;
    const key = `table:${table.id}` as const;
    items.set(key, {
      key,
      name: table.name,
      description: table.description ?? "",
      href: ROUTES.TABLE_DETAIL(table.id),
      table,
      departments: [],
      groups: [],
      organization: false,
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
