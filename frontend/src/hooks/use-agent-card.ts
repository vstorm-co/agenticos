"use client";

import { useQuery } from "@tanstack/react-query";
import { fetchAgentCard } from "@/lib/agent-card-api";
import { qk } from "@/lib/query-keys";

/** Discovery never fetches the stored spec merely to choose which page to render. */
export function useAgentCard(agentId: string | null) {
  return useQuery({
    queryKey: qk.agents.card(agentId ?? ""),
    queryFn: () => fetchAgentCard(agentId ?? ""),
    enabled: agentId !== null,
    retry: false,
  });
}
