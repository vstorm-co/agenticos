import type { AvatarMood } from "@/components/ui/avatar-face";
import type { ChatMessage, ToolCall } from "@/types";

/** Calls that take something in, by how their names start or what they are about. */
const READS =
  /^(?:agenticos_)?(?:search|read|get|list|fetch|find|query|lookup|look_up|browse|open|load|view|inspect)(?:_|$)|_(?:search|lookup)$/;

function callMood(call: ToolCall): AvatarMood {
  if (call.status === "awaiting_approval" || call.status === "awaiting_answer") return "waiting";
  // The agent got an error back and goes on by itself.
  if (call.status === "error") return "retrying";
  if (call.status !== "pending" && call.status !== "running") return "thinking";
  return READS.test(call.name.toLowerCase()) ? "reading" : "working";
}

/**
 * What the face beside an answer shows: the step the answer is at.
 *
 * Read off the last thing in the turn, since that is what is on screen under the
 * name. Absent for an answer that came and went, which wears its plain face.
 */
export function answerMood(message: ChatMessage): AvatarMood | undefined {
  if (message.runWaitingFor) return "waiting";
  if (message.runOverBudget) return "asleep";
  if (message.runFailed || message.runError) return "failed";
  if (message.wasStopped) return "stopped";
  if (!message.isStreaming) return undefined;
  const last = message.parts?.at(-1);
  if (last?.toolCall) return callMood(last.toolCall);
  return last?.type === "text" && last.content ? "writing" : "thinking";
}

/** Whether the conversation's last message is an answer that came whole. */
export function endedWithAnswer(last: ChatMessage | undefined): boolean {
  return (
    last?.role === "assistant" &&
    !last.isStreaming &&
    !last.wasStopped &&
    !last.runFailed &&
    !last.runError &&
    !last.runWaitingFor
  );
}
