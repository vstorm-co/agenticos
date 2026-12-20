"use client";

import { useMemo } from "react";

import { isRunnable } from "@/lib/explore";
import { useAgents } from "@/hooks/use-agents";
import { useAgentSelectionStore } from "@/stores";
import type { Mentionable } from "@/types/mention";

/**
 * The agents `@` offers to bring into a chat: every published agent the person
 * may run, but the one already answering. In a room every one of them, since
 * nobody answers there until named.
 *
 * Named in a message, one answers it - and the messages after it - as itself,
 * reading what the others said; the server checks it may run and that the chat
 * has room under the organization's limit. Off in windows fixed on one agent,
 * such as the Builder's test panel.
 */
export function useChatParticipants(enabled: boolean, inRoom = false): Mentionable[] {
  const { agents } = useAgents();
  const answering = useAgentSelectionStore((state) => state.selectedAgentId);
  return useMemo(
    () =>
      enabled
        ? agents
            // In a room nobody answers by default (#3902), so the picked agent is
            // one more to ask rather than the one already answering.
            .filter(
              (agent) =>
                agent.status === "published" &&
                isRunnable(agent) &&
                (inRoom ? !agent.personal_model_key : agent.id !== answering),
            )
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
    [agents, answering, enabled, inRoom],
  );
}
