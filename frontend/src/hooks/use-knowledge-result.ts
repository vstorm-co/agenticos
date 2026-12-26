"use client";

import { useQuery } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import type { KBDocumentList, KnowledgeBaseDetail } from "@/types/knowledge-base";

const READING_POLL_MS = 4_000;
const FILES = 5;

/**
 * A knowledge base and its first files, for a card beside a chat answer.
 *
 * `useKBDetail` is the knowledge page's hook: it also reads sources, connectors and
 * ingestion, none of which a card shows. Read again while a file is being read.
 */
export function useKnowledgeResult(id: string) {
  const base = useQuery({
    queryKey: qk.kb.detail(id),
    queryFn: () => apiClient.get<KnowledgeBaseDetail>(`/kb/${id}`),
    retry: false,
  });
  const files = useQuery({
    queryKey: qk.kb.documentsPage(id, 0, `limit=${FILES}`),
    queryFn: () => apiClient.get<KBDocumentList>(`/kb/${id}/documents?skip=0&limit=${FILES}`),
    enabled: base.data !== undefined,
    retry: false,
    refetchInterval: (query) =>
      query.state.data?.items.some((file) => file.status === "processing")
        ? READING_POLL_MS
        : false,
  });
  return {
    base: base.data,
    files: files.data?.items ?? [],
    total: files.data?.total ?? 0,
    // Both: "0 files" until the list arrives would be a claim, not a wait.
    isLoading: base.isLoading || files.isLoading,
    error: base.error,
    refetch: base.refetch,
    /** The list itself could not be read, so neither the files nor their number is known. */
    filesFailed: files.isError && files.data === undefined,
    refetchFiles: files.refetch,
  };
}
