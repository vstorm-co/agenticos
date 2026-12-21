import type { ChatMessage } from "@/types";
import type { Agent } from "@/types/agents";

/**
 * A room's own line: every message outside a thread. A reply in a room opens a
 * thread under the message it answers and is read in a side panel, not here (#3902).
 */
export function roomLine(messages: ChatMessage[]): ChatMessage[] {
  return messages.filter((message) => message.replyTo === undefined);
}

/**
 * Keep the room's joined turns and each thread's cards in publication order.
 * A joined turn takes its last segment's id and its first segment's render key.
 * Inserting replies at the end would make old versions look newer than edits.
 */
export function roomTurns(
  messages: readonly ChatMessage[],
  transcript: readonly ChatMessage[],
): ChatMessage[] {
  const turns = new Map(transcript.map((turn) => [turn.id, turn]));
  const ordered: ChatMessage[] = [];
  for (const message of messages) {
    const turn = message.replyTo ? message : turns.get(message.id);
    if (turn) ordered.push(turn);
  }
  return ordered;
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

/** The agents that answered in the room, threads included, once each, as the reader sees them. */
export function roomAgents(
  messages: ChatMessage[],
  agents: readonly Agent[],
  participants?: readonly { id: string }[],
): Agent[] {
  const ids = new Set(
    messages.flatMap((message) =>
      message.role === "assistant" && message.agentId ? [message.agentId] : [],
    ),
  );
  // The transcript is paged. Include earlier turns without disclosing an
  // agent the reader cannot see in the current catalog.
  for (const agent of participants ?? []) ids.add(agent.id);
  const known = new Map(agents.map((agent) => [agent.id, agent]));
  return [...ids].flatMap((id) => known.get(id) ?? []);
}

/** The names of the agents answering in the room now. */
export function answering(messages: ChatMessage[], agents: readonly Agent[]): string[] {
  return roomAgents(
    messages.filter((message) => message.isStreaming),
    agents,
  ).map((agent) => agent.name);
}
