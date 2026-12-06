"use client";

import { useQuery } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { AccountActivityList } from "@/types/account-activity";

const RECENT = 20;

/** What happened to the signed-in person's own account, newest first. */
export function useSecurityActivity() {
  return useQuery({
    queryKey: qk.accountActivity.mine(),
    queryFn: () =>
      apiClient.get<AccountActivityList>(`/users/me/security-activity?limit=${RECENT}`),
  });
}

/** What happened to the accounts of the active organization's members; Owners only. */
export function useMemberAccountActivity(organizationId: string) {
  return useQuery({
    queryKey: qk.accountActivity.members(organizationId),
    queryFn: () =>
      apiClient.get<AccountActivityList>(`/audit/member-accounts?limit=${RECENT}`, {
        headers: { "X-Organization-Id": organizationId },
      }),
  });
}
