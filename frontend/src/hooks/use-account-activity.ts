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

/** Read redacted activity in the requested organization, optionally for one member. */
export function useMemberAccountActivity(organizationId: string, memberId?: string) {
  const path = memberId
    ? `/audit/member-accounts/${encodeURIComponent(memberId)}`
    : "/audit/member-accounts";
  return useQuery({
    queryKey: qk.accountActivity.members(organizationId, memberId),
    queryFn: () =>
      apiClient.get<AccountActivityList>(`${path}?limit=${RECENT}`, {
        headers: { "X-Organization-Id": organizationId },
      }),
  });
}
