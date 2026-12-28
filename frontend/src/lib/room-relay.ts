import type { ChatMessage } from "@/types";
import type { Agent } from "@/types/agents";

/**
 * Who has the room's work now, and which agents the same message asked are still to
 * answer, in the order it named them.
 *
 * Read from the transcript: every agent's answer is a message of its own, so the ones
 * after the question say who has had their turn.
 */
export function roomRelay(
  messages: readonly ChatMessage[],
  agents: readonly Agent[],
): { holder: Agent; next: Agent[] } | null {
  const known = new Map(agents.map((agent) => [agent.id, agent]));
  const working = messages.findLast((message) => message.isStreaming && message.agentId);
  const holder = working?.agentId ? known.get(working.agentId) : undefined;
  if (!working || !holder) return null;
  const line = messages.filter(
    (message) =>
      message.replyTo?.messageId === working.replyTo?.messageId ||
      message.id === working.replyTo?.messageId,
  );
  const askedAt = line.findLastIndex(
    (message) =>
      message.role === "user" && message.mentions?.some((one) => one.kind === "participant"),
  );
  if (askedAt < 0) return { holder, next: [] };
  const had = new Set(line.slice(askedAt + 1).map((message) => message.agentId));
  const next = line[askedAt]!.mentions!.flatMap((one) =>
    one.kind === "participant" && !had.has(one.id) ? (known.get(one.id) ?? []) : [],
  );
  return { holder, next };
}
