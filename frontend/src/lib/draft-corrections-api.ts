import { apiClient } from "./api-client";

export interface DraftCorrection {
  version: number;
  field: number;
  text: string;
}

/**
 * Keep the person's own version of one part of a draft. `lesson_queued` says
 * whether the agent will read the edit for how they like such drafts written.
 */
export function correctDraft(
  conversationId: string,
  toolCallId: string,
  body: DraftCorrection,
): Promise<{ lesson_queued: boolean }> {
  return apiClient.post<{ lesson_queued: boolean }>(
    `/conversations/${encodeURIComponent(conversationId)}/drafts/${encodeURIComponent(toolCallId)}/corrections`,
    body,
  );
}
