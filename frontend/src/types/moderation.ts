/** Reports of objectionable messages, member blocks and consent to AI processing. */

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
  reporter_user_id: string;
  reporter_name: string;
  reported_user_id: string | null;
  reported_user_name: string | null;
  agent_id: string | null;
  agent_name: string | null;
  blocked_author: boolean;
  resolved_by_user_id: string | null;
  resolved_at: string | null;
  created_at: string;
}

export interface ContentReportList {
  items: ContentReport[];
  total: number;
}

export interface MemberBlock {
  user_id: string;
  name: string;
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
