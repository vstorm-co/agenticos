"use client";

import { useQuery } from "@tanstack/react-query";
import { fetchAgentCard } from "@/lib/agent-card-api";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

/** Discovery never fetches the stored spec merely to choose which page to render. */
export function useAgentCard(agentId: string | null) {
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const subjectId = useAuthStore((state) => state.sessionOwnerId);
  return useQuery({
    queryKey: qk.agents.card(agentId ?? "", organizationId, subjectId),
    queryFn: () => fetchAgentCard(agentId ?? ""),
    enabled: agentId !== null,
    retry: false,
  });
}
