"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";

import { useTenantId } from "@/hooks/use-organizations";
import {
  consentToAiProcessing,
  dismissContentReport,
  listBlockedMembers,
  listContentReports,
  readAiProcessing,
  removeReportedContent,
  reportMessage,
  unblockMember,
} from "@/lib/moderation-api";
import { asQueryData, readThrough } from "@/lib/offline/device-cache";
import { qk } from "@/lib/query-keys";

import type { ContentReportCreate, ReportStatus } from "@/types/moderation";

/** Reporting one message; a report that blocked its author refreshes the block list. */
export function useReportMessage(conversationId: string, messageId: string) {
  const queryClient = useQueryClient();
  const org = useTenantId();
  return useMutation({
    mutationFn: (body: ContentReportCreate) => reportMessage(conversationId, messageId, body),
    onSuccess: (filed) => {
      if (filed.blocked_author) {
        void queryClient.invalidateQueries({ queryKey: qk.moderation.blocks(org) });
      }
    },
  });
}

/** The organization's reports in one status, for the people who manage members. */
/** Reports in one status, newest first, a page at a time. */
export function useContentReports(status: ReportStatus, enabled: boolean) {
  const org = useTenantId();
  return useInfiniteQuery({
    queryKey: qk.moderation.reports(org, status),
    queryFn: ({ pageParam }) => listContentReports(status, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((count, page) => count + page.items.length, 0);
      return loaded < last.total ? loaded : undefined;
    },
    enabled: enabled && org !== null,
  });
}

export function useDecideReport() {
  const queryClient = useQueryClient();
  const org = useTenantId();
  const settle = () => queryClient.invalidateQueries({ queryKey: qk.moderation.allReports(org) });
  const dismiss = useMutation({ mutationFn: dismissContentReport, onSuccess: settle });
  const remove = useMutation({ mutationFn: removeReportedContent, onSuccess: settle });
  return { dismiss, remove };
}

/** The members the reader blocked in the active organization. */
export function useBlockedMembers() {
  const org = useTenantId();
  return useQuery({
    queryKey: qk.moderation.blocks(org),
    queryFn: listBlockedMembers,
    enabled: org !== null,
    staleTime: 60_000,
  });
}

/** The ids of the members the reader blocked, whose messages the chat folds away. */
export function useBlockedIds(): ReadonlySet<string> {
  const { data } = useBlockedMembers();
  return useMemo(() => new Set((data ?? []).map((block) => block.user_id)), [data]);
}

export function useUnblockMember() {
  const queryClient = useQueryClient();
  const org = useTenantId();
  return useMutation({
    mutationFn: unblockMember,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: qk.moderation.blocks(org) }),
  });
}

/** Where the reader's messages go, and whether they agreed to it in the phone app. */
export function useAiProcessing(enabled: boolean) {
  const org = useTenantId();
  return useQuery({
    queryKey: qk.moderation.aiProcessing(org),
    queryFn: (context) =>
      readThrough("ai-processing", readAiProcessing, {
        showFirst: asQueryData(context),
        // An agreement lasts. A copy from before it would ask again.
        canUseCopy: async (_store, copy) => copy.consented_at !== null,
      }),
    // Surface the manual retry after a stalled resume, including when offline.
    networkMode: "always",
    retry: false,
    enabled: enabled && org !== null,
  });
}

export function useConsentToAiProcessing() {
  const queryClient = useQueryClient();
  const org = useTenantId();
  return useMutation({
    mutationFn: consentToAiProcessing,
    onSuccess: (read) => queryClient.setQueryData(qk.moderation.aiProcessing(org), read),
  });
}
