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

/** Providers may reuse call ids across turns. Use the transcript's stable key
 * so a pending card stays selected when the server assigns its message id. */
export function appsOfTurn(calls: ToolCall[], turn?: ChatMessage): ChatApp[] {
  const apps = new Map<string, ChatApp>();
  for (const call of calls) {
    if (call.ui_visibility || toolLookupName(call) !== "publish_artifact") continue;
    const published =
      call.status === "completed" && typeof call.result === "string"
        ? parsePublishedArtifact(call.result)
        : null;
    if (
      !published &&
      !(turn?.isStreaming && (call.status === "pending" || call.status === "running"))
    )
      continue;
    const key = published ? `app:${published.artifactId}` : `pending:${call.id}`;
    apps.delete(key);
    const id = turn ? JSON.stringify([turn.renderKey ?? turn.id, call.id]) : call.id;
    apps.set(key, { id, agentId: turn?.agentId, call, published });
  }
  return [...apps.values()];
}

/** Cards in earlier answers still open the version published in that turn. */
export function conversationApps(messages: readonly ChatMessage[]): ChatApp[] {
  return messages
    .flatMap((message) =>
      message.role === "assistant" ? appsOfTurn(toolCallsOf(message), message) : [],
    )
    .reverse();
}

/** Files lists the latest version of each App once, newest first. */
export function latestApps(apps: readonly ChatApp[]): ChatApp[] {
  const seen = new Set<string>();
  return apps.filter((app) => {
    if (!app.published) return true;
    const id = app.published.artifactId;
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}
