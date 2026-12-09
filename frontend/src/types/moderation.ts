/** Reports of objectionable messages, member blocks and consent to AI processing. */

import type { ChatPerson, ConversationAgent } from "./conversation";

export const REPORT_REASONS = ["offensive", "harassment", "harmful", "spam", "other"] as const;
export type ReportReason = (typeof REPORT_REASONS)[number];
export type ReportStatus = "open" | "dismissed" | "content_removed";

export interface ContentReportCreate {
  reason: ReportReason;
  note: string | null;
  block_author: boolean;
}

export interface ContentReportFiled {
  id: string;
  blocked_author: boolean;
}

export interface ContentReport {
  id: string;
  reason: ReportReason;
  note: string | null;
  status: ReportStatus;
  message_role: "user" | "assistant";
  excerpt: string;
  message_id: string | null;
  conversation_id: string | null;
  reporter: ChatPerson;
  /** Who wrote it; null for an agent's answer or an account since deleted. */
  reported_user: ChatPerson | null;
  /** The agent that wrote it, while it exists. */
  agent: ConversationAgent | null;
  blocked_author: boolean;
  resolved_by_user_id: string | null;
  resolved_at: string | null;
  created_at: string;
}

export interface ContentReportList {
  items: ContentReport[];
  total: number;
}

export interface MemberBlock extends ChatPerson {
  email: string;
  blocked_at: string;
}

export interface AiProvider {
  name: string;
  models: string[];
}

export interface AiProcessing {
  consented_at: string | null;
  providers: AiProvider[];
}
