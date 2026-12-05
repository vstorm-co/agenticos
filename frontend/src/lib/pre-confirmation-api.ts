/**
 * What the signed-in account set up before its address was confirmed.
 *
 * The first confirmation of an address can come from someone other than whoever
 * held the password before, so it pauses what runs on its own as the account and
 * leaves this review: the owner turns back on what they recognise and deletes
 * what they do not.
 */

import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";

export type PreConfirmationKind =
  | "routine"
  | "workflow_trigger"
  | "table_trigger"
  | "watch"
  | "mcp_connection"
  | "agent"
  | "organization";

export type PreConfirmationAction = "resume" | "delete";

export interface PreConfirmationItem {
  kind: PreConfirmationKind;
  id: string;
  name: string;
  organization_id: string | null;
  organization_name: string | null;
  /** The agent a routine belongs to, or the workflow a trigger starts. */
  parent_id: string | null;
  created_at: string;
  /** Whether it runs now; null for something that does not run on its own. */
  is_active: boolean | null;
  actions: PreConfirmationAction[];
}

export interface PreConfirmationList {
  /** Null when there is nothing to review. */
  confirmed_at: string | null;
  items: PreConfirmationItem[];
}

export interface PreConfirmationStep {
  kind: PreConfirmationKind;
  id: string;
  action: PreConfirmationAction;
}

const BASE = "/users/me/pre-confirmation";

export const preConfirmationApi = {
  list: () => apiClient.get<PreConfirmationList>(BASE),
  act: ({ kind, id, action }: PreConfirmationStep) =>
    apiClient.post<null>(`${BASE}/${kind}/${id}/${action}`),
  dismiss: () => apiClient.post<null>(`${BASE}/dismiss`),
};

/** A routine refused to run again until its owner reviews its sources. */
export function routineSourcesRequired(error: unknown): boolean {
  return error instanceof ApiError && error.code === "ROUTINE_SOURCES_REVIEW_REQUIRED";
}
