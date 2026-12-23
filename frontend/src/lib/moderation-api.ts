import { apiClient } from "./api-client";

import type {
  AiProcessing,
  ContentReport,
  ContentReportCreate,
  ContentReportFiled,
  ContentReportList,
  MemberBlock,
  ReportStatus,
} from "@/types/moderation";

/** Report a message the caller can read, and block its author when asked. */
export function reportMessage(
  conversationId: string,
  messageId: string,
  body: ContentReportCreate,
): Promise<ContentReportFiled> {
  return apiClient.post<ContentReportFiled>(
    `/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}/report`,
    body,
  );
}

export const REPORT_PAGE_SIZE = 50;

export function listContentReports(status: ReportStatus, skip = 0): Promise<ContentReportList> {
  return apiClient.get<ContentReportList>(
    `/content-reports?status=${status}&skip=${skip}&limit=${REPORT_PAGE_SIZE}`,
  );
}

export function dismissContentReport(reportId: string): Promise<ContentReport> {
  return apiClient.post<ContentReport>(`/content-reports/${encodeURIComponent(reportId)}/dismiss`);
}

export function removeReportedContent(reportId: string): Promise<ContentReport> {
  return apiClient.post<ContentReport>(
    `/content-reports/${encodeURIComponent(reportId)}/remove-content`,
  );
}

export async function listBlockedMembers(): Promise<MemberBlock[]> {
  return (await apiClient.get<{ items: MemberBlock[] }>("/users/me/blocks")).items;
}

export function unblockMember(userId: string): Promise<unknown> {
  return apiClient.delete(`/users/me/blocks/${encodeURIComponent(userId)}`);
}

export function readAiProcessing(): Promise<AiProcessing> {
  return apiClient.get<AiProcessing>("/users/me/ai-processing", {
    signal: AbortSignal.timeout(10_000),
  });
}

export function consentToAiProcessing(): Promise<AiProcessing> {
  return apiClient.post<AiProcessing>("/users/me/ai-processing/consent");
}
