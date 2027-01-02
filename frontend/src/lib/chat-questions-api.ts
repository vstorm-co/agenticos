import { apiClient } from "@/lib/api-client";

export interface WaitingChatQuestion {
  run_id: string;
  conversation_id: string;
  conversation_title: string | null;
  agent_id: string;
  agent_name: string;
  expires_at: string;
}

export interface WaitingChatQuestions {
  items: WaitingChatQuestion[];
  total: number;
}

export function listWaitingChatQuestions(skip: number) {
  return apiClient.get<WaitingChatQuestions>("/conversations/waiting-questions", {
    params: { skip: String(skip) },
  });
}
