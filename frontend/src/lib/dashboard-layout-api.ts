/**
 * API client for a person's saved dashboard arrangement.
 *
 * The layout is per user, organization and view; the active organization travels
 * on the header `apiClient` already attaches, so these calls carry no org id of
 * their own. A 404 from GET is not an error here - it is the signal that the
 * person has saved nothing and the audience default should stand - so it is
 * turned into `null` rather than thrown.
 */

import { ApiError, apiClient } from "./api-client";
import type { DashboardView } from "./dashboard/layouts";
import type { StoredEntry } from "./dashboard/preference";

export interface StoredLayout {
  entries: StoredEntry[];
}

const path = (view: DashboardView) => `/me/dashboard-layout?view=${view}`;

export async function getLayout(view: DashboardView): Promise<StoredLayout | null> {
  try {
    return await apiClient.get<StoredLayout>(path(view));
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export async function putLayout(
  view: DashboardView,
  entries: StoredEntry[],
): Promise<StoredLayout> {
  return apiClient.put<StoredLayout>(path(view), { entries });
}

export async function deleteLayout(view: DashboardView): Promise<void> {
  await apiClient.delete(path(view));
}
