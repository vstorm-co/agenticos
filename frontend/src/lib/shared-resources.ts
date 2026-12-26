import { toolLookupName } from "@/lib/tool-identity";
import type { ToolCall } from "@/types";
import type { SharingResourceType } from "@/types/sharing";

/** A resource whose access a turn changed, and whom it let in or moved. */
export interface SharedResource {
  type: SharingResourceType;
  id: string;
  /** The people and groups the turn named, marked on the card as new. */
  subjects: string[];
}

/** The platform tools name a resource by its API root; sharing names it by its kind. */
export const SHARED_TYPES: Record<string, SharingResourceType> = {
  agents: "agent",
  projects: "project",
  apps: "artifact",
  tables: "table",
  workflows: "workflow",
  skills: "skill",
  kb: "collection",
  context: "context",
  datasets: "dataset",
};

const TOOLS = new Set([
  "agenticos_share_resource",
  "agenticos_unshare_resource",
  "agenticos_set_resource_visibility",
]);

function refused(result: unknown): boolean {
  const body = typeof result === "string" ? result : JSON.stringify(result ?? null);
  return /^\s*\{\s*"error"\s*:/.test(body);
}

/** Every resource whose access the turn really changed, once each. */
export function sharedResources(calls: readonly ToolCall[]): SharedResource[] {
  const found = new Map<string, SharedResource>();
  for (const call of calls) {
    const tool = toolLookupName(call);
    if (!TOOLS.has(tool) || call.status !== "completed" || refused(call.result)) continue;
    const { kind, resource_id: id, user_id: user, group_id: group } = call.args;
    const type = typeof kind === "string" ? SHARED_TYPES[kind] : undefined;
    if (!type || typeof id !== "string") continue;
    const key = `${type}:${id}`;
    const entry = found.get(key) ?? { type, id, subjects: [] };
    if (tool === "agenticos_share_resource")
      for (const subject of [user, group])
        if (typeof subject === "string" && !entry.subjects.includes(subject))
          entry.subjects.push(subject);
    found.set(key, entry);
  }
  return [...found.values()];
}
