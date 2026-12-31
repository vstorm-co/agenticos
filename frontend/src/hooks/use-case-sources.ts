import { useQuery } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { Conversation, ConversationMessage } from "@/types/conversation";

/** As many chats as are worth looking through for a question. */
const CHATS = 20;
/** The transcript route's own ceiling is higher; a case comes from what was said lately. */
const TURNS = 100;

/** The reader's newest chats, to take a question from. */
export function useCaseSourceChats() {
  const { data, isLoading } = useQuery({
    queryKey: qk.datasets.sourceChats(),
    queryFn: () =>
      apiClient.get<{ items: Conversation[] }>(
        `/conversations?limit=${CHATS}&include_archived=true&favourites_first=false`,
      ),
  });
  return { chats: data?.items ?? [], isLoading };
}

/** What was said in one of them, without the turns that hold no text. */
export function useCaseSourceTurns(conversationId: string) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.datasets.sourceTurns(conversationId),
    queryFn: () =>
      apiClient.get<{ items: ConversationMessage[] }>(
        `/conversations/${encodeURIComponent(conversationId)}/messages?latest=true&limit=${TURNS}`,
      ),
  });
  const turns = (data?.items ?? []).filter(
    (turn) => turn.role !== "system" && turn.content.trim() !== "",
  );
  return { turns, isLoading, error, refetch };
}
