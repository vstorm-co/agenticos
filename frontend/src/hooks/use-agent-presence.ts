"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  answerParkedRun,
  fetchAgentPresence,
  setAgentPin,
  type AgentPresenceList,
  type QuestionAnswer,
} from "@/lib/agent-presence-api";
import { asQueryData, readThrough } from "@/lib/offline/device-cache";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";
import { useAuthStore } from "@/stores/auth-store";

/** While an agent works: often enough that a finished step reads as finished. */
export const PRESENCE_BUSY_MS = 5_000;
/** Nothing in flight here: a routine starting, a chat in another tab or a pin elsewhere
 * can still change it, and a turn in this tab asks again at once. */
export const PRESENCE_IDLE_MS = 15_000;

/** Who is there, without what they were doing: a copy cannot say what is running now. */
const resting = (list: AgentPresenceList): AgentPresenceList => ({
  ...list,
  items: list.items.map((agent) => ({ ...agent, state: "idle", runs: [] })),
});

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
    queryFn: async (context) => {
      const live = fetchAgentPresence();
      const kept = await readThrough("presence", () => live.then(resting), {
        showFirst: asQueryData(context),
      });
      return live.catch(() => kept);
    },
    networkMode: "offlineFirst",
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

/**
 * Answer a waiting run from the sidebar. The list is asked again as soon as the
 * answer is sent - the run is working again by then, long before the request
 * that continues it returns - and once more when it does.
 */
export function useAnswerParkedRun() {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["agents", "presence"] });
  return useMutation({
    mutationFn: ({
      runId,
      responses,
    }: {
      runId: string;
      responses: Record<string, QuestionAnswer[]>;
    }) => {
      const sent = answerParkedRun(runId, responses);
      window.setTimeout(() => void refresh(), 1_000);
      return sent;
    },
    onSettled: refresh,
  });
}
