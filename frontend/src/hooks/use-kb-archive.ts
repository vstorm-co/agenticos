"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import type { KnowledgeBaseArchiveImpact, KnowledgeBaseDetail } from "@/types";

/**
 * The live agents that bind a knowledge base, read while its archive confirmation
 * is open. Never cached: an agent bound a minute ago belongs in the list.
 */
export function useKBArchiveImpact(kbId: string, enabled: boolean) {
  const { data, isFetching, error } = useQuery({
    queryKey: qk.kb.archiveImpact(kbId),
    queryFn: () => apiClient.get<KnowledgeBaseArchiveImpact>(`/kb/${kbId}/archive-impact`),
    enabled,
    staleTime: 0,
  });
  return {
    impact: data ?? null,
    /** A current answer is in hand: not a cached one being re-read, not a failure. */
    current: data !== undefined && !isFetching && error === null,
    failed: error !== null,
  };
}

/**
 * Whether the caller may restore one base, asked of the base itself: the listing
 * carries no write decision, and a grant can widen it for one base alone.
 */
export function useKBCanRestore(kbId: string) {
  const { data } = useQuery({
    queryKey: qk.kb.detail(kbId),
    queryFn: () => apiClient.get<KnowledgeBaseDetail>(`/kb/${kbId}`),
    retry: false,
  });
  return data?.can_edit === true;
}

/** Archive and restore a knowledge base; every list and detail that shows it is refreshed. */
export function useKBArchive() {
  const queryClient = useQueryClient();
  const t = useTranslations("knowledgeBases");
  const tErrors = useTranslations("errors");
  const settle = (message: string) => async () => {
    await queryClient.invalidateQueries({ queryKey: qk.kb.all() });
    toast.success(message);
  };
  const onError = (error: unknown) => toast.error(getErrorMessage(error, tErrors));
  const archive = useMutation({
    mutationFn: (kbId: string) => apiClient.post<KnowledgeBaseDetail>(`/kb/${kbId}/archive`),
    onSuccess: settle(t("archived")),
    onError,
  });
  const restore = useMutation({
    mutationFn: (kbId: string) => apiClient.post<KnowledgeBaseDetail>(`/kb/${kbId}/unarchive`),
    onSuccess: settle(t("restored")),
    onError,
  });
  return { archive, restore };
}
