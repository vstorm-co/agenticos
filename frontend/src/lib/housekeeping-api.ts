/**
 * API client for the organization's housekeeping thresholds.
 *
 * Each suggestion type is raised once a resource has gone unused for its number
 * of days, and an organization may switch a type off. The server resolves every
 * type against its default, so a read always holds all of them.
 */

import { apiClient } from "./api-client";

/** Every suggestion type, in the order the settings card shows them. */
export const HOUSEKEEPING_RULES = [
  "agent",
  "workflow",
  "routine_unread",
  "routine_paused",
  "knowledge_base",
  "skill",
  "mcp_connection",
  "channel_bot",
  "api_access_unused",
  "api_access_never_used",
  "delete_after_archived",
] as const;

export type HousekeepingRuleKey = (typeof HOUSEKEEPING_RULES)[number];

export interface HousekeepingRule {
  enabled: boolean;
  days: number;
}

export type HousekeepingSettings = Record<HousekeepingRuleKey, HousekeepingRule>;

/** The types to change; a type or a field left out keeps its current value. */
export type HousekeepingSettingsUpdate = Partial<
  Record<HousekeepingRuleKey, Partial<HousekeepingRule>>
>;

/** The smallest and largest threshold a type accepts, as the server checks it. */
export function dayBounds(key: HousekeepingRuleKey): { min: number; max: number } {
  return key === "delete_after_archived" ? { min: 90, max: 1095 } : { min: 7, max: 730 };
}

const PATH = "/housekeeping/settings";

export async function getHousekeepingSettings(): Promise<HousekeepingSettings> {
  return apiClient.get<HousekeepingSettings>(PATH);
}

export async function updateHousekeepingSettings(
  update: HousekeepingSettingsUpdate,
): Promise<HousekeepingSettings> {
  return apiClient.patch<HousekeepingSettings>(PATH, update);
}
