"use client";

import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { useAuthStore, useOrgStore } from "@/stores";
import type { RagCall, RagDetail, RagOperation } from "@/types/rag-activity";

export const RAG_PAGE_SIZE = 50;

function useIdentity() {
  const org = useOrgStore((state) => state.activeOrgId);
  const user = useAuthStore((state) => state.user?.id);
  return { org, user };
}

export function useRagActivity(
  from: string,
  to: string,
  operation: RagOperation | "all",
  page: number,
) {
  const { org, user } = useIdentity();
  const params = {
    started_from: from,
    started_to: to,
    ...(operation === "all" ? {} : { operation }),
    limit: String(RAG_PAGE_SIZE),
    skip: String(page * RAG_PAGE_SIZE),
  };
  return useQuery({
    queryKey: qk.runs.rag(org, user, params),
    queryFn: () => apiClient.get<{ items: RagCall[]; total: number }>("/runs/rag", { params }),
    refetchInterval: page === 0 ? 10000 : false,
    staleTime: 0,
    enabled: Boolean(org && user),
  });
}

export function useRagDetail(id: string) {
  const { org, user } = useIdentity();
  return useQuery({
    queryKey: qk.runs.ragDetail(org, user, id),
    queryFn: () => apiClient.get<RagDetail>(`/runs/rag/${id}`),
    // A detail can contain a private document. Recheck access on every open.
    gcTime: 0,
    staleTime: 0,
    retry: false,
    enabled: Boolean(org && user),
  });
}
