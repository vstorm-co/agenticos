import type { ChatMessage } from "@/types";
import type { ChatState } from "@/stores/chat-store";

/** Discard the body and every rendered derivative. Keep the root address for its replies. */
export function removeFromRoom(messages: ChatState["updateMessagesWhere"], ids: string[]): void {
  const removed = new Set(ids);
  messages(
    (row) => removed.has(row.id) || (!!row.replyTo && removed.has(row.replyTo.messageId)),
    (row): ChatMessage => {
      const replyTo =
        row.replyTo && removed.has(row.replyTo.messageId)
          ? { ...row.replyTo, excerpt: "" }
          : row.replyTo;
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
