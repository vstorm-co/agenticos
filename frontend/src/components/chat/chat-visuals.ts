import { toolCallsOf } from "@/lib/chat-sources";
import { toolLookupName } from "@/lib/tool-identity";
import { isVisualTool, mayShow, resolveVisual, REVISE, type VisualKind } from "@/lib/visuals";
import type { ChatMessage, ToolCall } from "@/types";

export interface ChatVisual {
  /** The call that drew it, which is what its panel in the answer goes by. */
  id: string;
  title: string;
  kind: VisualKind;
  content: string;
}

/**
 * The finished drawings of a conversation, newest first.
 *
 * The same ones its answers show: a drawing revised in its own turn gives way to
 * the revision, so opening one always finds the panel that holds it.
 */
export function conversationVisuals(messages: readonly ChatMessage[]): ChatVisual[] {
  const known = new Map<string, ToolCall>();
  const found: ChatVisual[] = [];
  for (const message of messages) {
    if (message.role !== "assistant") continue;
    const calls = toolCallsOf(message).filter((call) => isVisualTool(toolLookupName(call)));
    for (const call of calls) known.set(call.id, call);
    const revised = new Set(
      calls
        .filter((call) => toolLookupName(call) === REVISE && mayShow(call))
        .map((call) => call.args.visual_id),
    );
    for (const call of calls) {
      if (call.status !== "completed" || revised.has(call.id) || !mayShow(call)) continue;
      const visual = resolveVisual(call, known);
      if (visual)
        found.push({
          id: call.id,
          title: visual.title,
          kind: visual.kind,
          content: visual.content,
        });
    }
  }
  return found.reverse();
}
