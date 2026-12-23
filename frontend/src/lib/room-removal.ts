import type { QueryClient } from "@tanstack/react-query";

import { qk } from "@/lib/query-keys";
import type { WireReply } from "@/lib/conversation-to-chat";
import type { ChatMessage, MessageReply } from "@/types";
import type { ConversationMessage } from "@/types/conversation";
import type { ChatState } from "@/stores/chat-store";
import type { ConversationState } from "@/stores/conversation-store";

/** The quote above a reply, without the words of a message taken back. */
function unquoted(reply: MessageReply, removed: ReadonlySet<string>): MessageReply {
  return {
    ...reply,
    excerpt: removed.has(reply.messageId) ? "" : reply.excerpt,
    ...(reply.quoted && { quoted: unquoted(reply.quoted, removed) }),
  };
}

/** Discard the body and every rendered derivative. Keep the root address for its replies. */
function removeDrawn(messages: ChatState["updateMessagesWhere"], removed: ReadonlySet<string>) {
  const quotes = (reply: MessageReply | undefined): boolean =>
    !!reply && (removed.has(reply.messageId) || quotes(reply.quoted));
  messages(
    (row) => removed.has(row.id) || quotes(row.replyTo),
    (row): ChatMessage => {
      const replyTo = row.replyTo && unquoted(row.replyTo, removed);
      if (!removed.has(row.id)) return { ...row, replyTo };
      return {
        id: row.id,
        renderKey: row.renderKey,
        conversationId: row.conversationId,
        timestamp: row.timestamp,
        role: row.role,
        sender: row.sender,
        agentId: row.agentId,
        content: "",
        roomRemoved: true,
        replyTo,
      };
    },
  );
}

/** The same of the rows as the server sent them, which older pages are merged into. */
export function withoutRemoved(
  rows: ConversationMessage[],
  removed: ReadonlySet<string>,
): ConversationMessage[] {
  if (removed.size === 0) return rows;
  const quote = (reply: WireReply): WireReply => ({
    ...reply,
    excerpt: removed.has(reply.message_id) ? "" : reply.excerpt,
    ...(reply.quoted && { quoted: quote(reply.quoted) }),
  });
  return rows.map((row) => {
    const reply_to = row.reply_to && quote(row.reply_to);
    if (!removed.has(row.id)) return reply_to ? { ...row, reply_to } : row;
    return {
      id: row.id,
      conversation_id: row.conversation_id,
      role: row.role,
      created_at: row.created_at,
      sender: row.sender,
      agent_id: row.agent_id,
      content: "",
      room_removed: true,
      reply_to,
    };
  });
}

/** Take messages back everywhere this tab holds them, whatever it still loads of the room. */
/** Everything else that quotes a room's messages - its pins, a search, what was missed - is read again. */
export function forgetRoomQuotes(queryClient: QueryClient, roomId: string): void {
  for (const quotes of [
    qk.rooms.activityOf(roomId),
    qk.rooms.searchesOf(roomId),
    qk.rooms.catchUpsOf(roomId),
  ])
    void queryClient.invalidateQueries({ queryKey: quotes });
}

export function removeFromRoom(
  chat: Pick<ChatState, "updateMessagesWhere">,
  conversation: Pick<ConversationState, "removeMessages">,
  ids: string[],
): void {
  removeDrawn(chat.updateMessagesWhere, new Set(ids));
  conversation.removeMessages(ids);
}
