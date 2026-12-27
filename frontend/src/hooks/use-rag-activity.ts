"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import type { RunSortKey } from "@/components/runs/run-table";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { DASHBOARD_FRESHNESS } from "@/lib/query-freshness";
import { useAuthStore, useOrgStore } from "@/stores";
import type { ActivityItem, ActivityRow, RagDetail, RagOperation } from "@/types/rag-activity";

function useIdentity() {
  const org = useOrgStore((state) => state.activeOrgId);
  const user = useAuthStore((state) => state.user?.id);
  return { org, user };
}

/** Agent runs and model calls in one order; an `operation` lists that kind of call alone. */
export function useActivityFeed({
  startedFrom,
  startedTo,
  operation,
  orderBy = "started_at",
  descending = true,
  skip = 0,
  enabled = true,
}: {
  startedFrom: string;
  startedTo: string;
  operation?: RagOperation;
  orderBy?: RunSortKey;
  descending?: boolean;
  skip?: number;
  enabled?: boolean;
}) {
  const { org, user } = useIdentity();
  const params: Record<string, string> = {
    started_from: startedFrom,
    started_to: startedTo,
    ...(operation && { operation }),
    ...(orderBy !== "started_at" && { order_by: orderBy }),
    ...(!descending && { descending: "false" }),
    ...(skip > 0 && { skip: String(skip) }),
  };
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.runs.feed(org, user, params),
    queryFn: () =>
      apiClient.get<{ items: ActivityItem[]; total: number }>("/runs/feed", { params }),
    enabled,
    ...DASHBOARD_FRESHNESS,
  });
  const rows = useMemo<ActivityRow[]>(
    () => data?.items.map((item) => (item.kind === "run" ? item.run : item.call)) ?? [],
    [data],
  );
  return { rows, total: data?.total ?? 0, isLoading, error, refetch };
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
