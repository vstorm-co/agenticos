"use client";

import { useQuery } from "@tanstack/react-query";

import { fetchPersonCard } from "@/lib/people-api";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

/**
 * A member's card in the active organization, read only while it is open: a
 * screen draws many faces, and few of them are ever clicked.
 */
export function usePersonCard(userId: string, open: boolean) {
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const subjectId = useAuthStore((state) => state.sessionOwnerId);
  return useQuery({
    queryKey: qk.people.card(organizationId, userId, subjectId),
    queryFn: () => fetchPersonCard(userId),
    enabled: open && organizationId !== null,
  });
}
