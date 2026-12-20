import { toolCallsOf } from "@/lib/chat-sources";
import { parsePublishedArtifact, type PublishedArtifactPayload } from "@/lib/published-artifact";
import { toolLookupName } from "@/lib/tool-identity";
import type { ChatMessage, ToolCall } from "@/types";

// Stop growing the static snapshot when large inline assets arrive.
export const MAX_PREVIEW_CHARS = 512 * 1024;

export interface ChatApp {
  id: string;
  agentId?: string;
  call: ToolCall;
  published: PublishedArtifactPayload | null;
}

/** Keep the last version shown in this chat. A pending call survives only while
 * the message is streaming, never as a speculative entry on a later visit. */
export function conversationApps(messages: readonly ChatMessage[]): ChatApp[] {
  const apps = new Map<string, ChatApp>();
  for (const message of messages) {
    if (message.role !== "assistant") continue;
    for (const call of toolCallsOf(message)) {
      if (call.ui_visibility || toolLookupName(call) !== "publish_artifact") continue;
      const published =
        call.status === "completed" && typeof call.result === "string"
          ? parsePublishedArtifact(call.result)
          : null;
      if (
        !published &&
        !(message.isStreaming && (call.status === "pending" || call.status === "running"))
      )
        continue;
      // RunFrames makes call ids unique within a conversation. Unlike the
      // optimistic message id, this one survives message_saved.
      const id = call.id;
      const key = published ? `app:${published.artifactId}` : `pending:${id}`;
      apps.delete(key);
      apps.set(key, { id, agentId: message.agentId, call, published });
    }
  }
  return [...apps.values()].reverse();
}
