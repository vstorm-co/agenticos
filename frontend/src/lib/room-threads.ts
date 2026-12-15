import type { ChatMessage } from "@/types";

/**
 * A room's own line: every message outside a thread. A reply in a room opens a
 * thread under the message it answers and is read in a side panel, not here (#3902).
 */
export function roomLine(messages: ChatMessage[]): ChatMessage[] {
  return messages.filter((message) => message.replyTo === undefined);
}

/** Each thread's replies, oldest first, by the id of the message heading it. */
export function threadsOf(messages: ChatMessage[]): Map<string, ChatMessage[]> {
  const threads = new Map<string, ChatMessage[]>();
  for (const message of messages) {
    const root = message.replyTo?.messageId;
    if (root === undefined) continue;
    const replies = threads.get(root);
    if (replies === undefined) threads.set(root, [message]);
    else replies.push(message);
  }
  return threads;
}
