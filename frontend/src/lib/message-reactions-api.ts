import { apiClient } from "./api-client";

import type { ReactionGroup } from "@/types/chat";

function reactionUrl(conversationId: string, messageId: string, emoji: string): string {
  return `/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}/reactions/${encodeURIComponent(emoji)}`;
}

/** Put the reader's emoji on a message; the message's reactions come back. */
export async function addReaction(
  conversationId: string,
  messageId: string,
  emoji: string,
): Promise<ReactionGroup[]> {
  const answer = await apiClient.put<{ items: ReactionGroup[] }>(
    reactionUrl(conversationId, messageId, emoji),
  );
  return answer.items;
}

/** Take the reader's emoji off a message; what is left comes back. */
export async function removeReaction(
  conversationId: string,
  messageId: string,
  emoji: string,
): Promise<ReactionGroup[]> {
  const answer = await apiClient.delete<{ items: ReactionGroup[] }>(
    reactionUrl(conversationId, messageId, emoji),
  );
  return answer.items;
}
