"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { fetchAgentPresence, setAgentPin, type AgentPresenceList } from "@/lib/agent-presence-api";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

/** While an agent works: often enough that a finished step reads as finished. */
export const PRESENCE_BUSY_MS = 5_000;
/** Nothing in flight: only a routine starting, or a pin from another tab, can change it. */
export const PRESENCE_IDLE_MS = 30_000;

/** How soon to ask again: soon while one of the agents works, later otherwise. */
export function pollEvery(list: AgentPresenceList | undefined): number {
  const busy = list?.items.some((agent) => agent.state === "thinking" || agent.state === "working");
  return busy ? PRESENCE_BUSY_MS : PRESENCE_IDLE_MS;
}

/**
 * The caller's agents and what each is doing for them, polled - quickly while
 * one of them works, slowly otherwise. The query layer stops it while the tab
 * is hidden.
 */
export function useAgentPresence(enabled = true) {
  const organizationId = useOrgStore((state) => state.activeOrgId);
  const subjectId = useAuthStore((state) => state.sessionOwnerId);
  return useQuery({
    queryKey: qk.agents.presence(organizationId, subjectId),
    queryFn: fetchAgentPresence,
    enabled: enabled && organizationId !== null,
    refetchInterval: (query) => pollEvery(query.state.data),
  });
}

/** Pin or unpin one agent in the caller's list. */
export function useSetAgentPin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ agentId, pinned }: { agentId: string; pinned: boolean }) =>
      setAgentPin(agentId, pinned),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["agents", "presence"] }),
  });
}
