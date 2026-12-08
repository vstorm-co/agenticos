"use client";

import { useMemo } from "react";

import { useAgents } from "@/hooks/use-agents";
import { useAgentSelectionStore } from "@/stores";
import type { Mentionable } from "@/types/mention";

/**
 * The agents `@` offers to bring into a chat: every published agent the person
 * may run, but the one already answering.
 *
 * Named in a message, one answers it - and the messages after it - as itself,
 * reading what the others said; the server checks it may run and that the chat
 * has room under the organization's limit. Off in windows fixed on one agent,
 * such as the Builder's test panel.
 */
export function useChatParticipants(enabled: boolean): Mentionable[] {
  const { agents } = useAgents();
  const answering = useAgentSelectionStore((state) => state.selectedAgentId);
  return useMemo(
    () =>
      enabled
        ? agents
            .filter((agent) => agent.status === "published" && agent.id !== answering)
            .map((agent) => ({
              kind: "participant" as const,
              id: agent.id,
              name: agent.name,
              detail: agent.description || null,
              slug: agent.slug,
              has_avatar: agent.has_avatar,
              avatar_color: agent.avatar_color,
            }))
        : [],
    [agents, answering, enabled],
  );
}
