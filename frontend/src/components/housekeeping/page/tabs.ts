import type { HousekeepingResourceType } from "@/lib/housekeeping-api";

/** The Housekeeping page's tabs, in the order the page shows them. */
export const PAGE_TABS = ["review", "hidden", "history"] as const;

export type PageTab = (typeof PAGE_TABS)[number];

/** The tab a `?tab=` value names; anything else is To review, the page's first. */
export function parsePageTab(value: string | null): PageTab {
  return PAGE_TABS.find((tab) => tab === value) ?? "review";
}

/** A `?tab=` value older links carry, meaning To review filtered to what falls due this week. */
export const COMING_UP_TAB = "coming-up";

/** One resource a `?item=` or `?resource=` value names, as `<type>:<id>`. */
export interface ItemRef {
  type: HousekeepingResourceType;
  id: string;
}

/** Every type a resource on the Housekeeping page can be. */
export const ITEM_TYPES: readonly HousekeepingResourceType[] = [
  "agent",
  "workflow",
  "routine",
  "watch",
  "knowledge_base",
  "skill",
  "skill_fork",
  "mcp_connection",
  "channel_bot",
  "api_key",
  "secret",
  "eval_suite",
  "model_profile",
  "member",
];

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The resource a `<type>:<id>` value names, or null for anything else. */
export function parseItemRef(value: string | null): ItemRef | null {
  if (value === null) return null;
  const [type, id, ...rest] = value.split(":");
  const known = ITEM_TYPES.find((candidate) => candidate === type);
  return known !== undefined && id !== undefined && rest.length === 0 && UUID.test(id)
    ? { type: known, id }
    : null;
}

export function itemRef(type: HousekeepingResourceType, id: string): string {
  return `${type}:${id}`;
}
