"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import type { RunSortKey } from "@/components/runs/run-table";
import { useRuns } from "@/hooks/use-runs";
import { apiClient } from "@/lib/api-client";
import { periodEnd, periodStart, type Period } from "@/lib/dashboard/period";
import { qk } from "@/lib/query-keys";
import { DASHBOARD_FRESHNESS } from "@/lib/query-freshness";
import { isNarrowed, typeOperation, type RunFilters } from "@/lib/runs/filter-params";
import { activityQuery } from "@/lib/runs/run-query";
import { useAuthStore, useOrgStore } from "@/stores";
import type { ActivityItem, ActivityRow, RagDetail, RagOperation } from "@/types/rag-activity";
import type { RunsLeftOut } from "@/types/runs";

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
  includeBackground,
  orderBy = "started_at",
  descending = true,
  skip = 0,
  enabled = true,
}: {
  startedFrom: string;
  startedTo: string;
  operation?: RagOperation;
  /** `false` leaves out platform work, as it does in `useRuns`. */
  includeBackground?: boolean;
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
    ...(includeBackground === false && { include_background: "false" }),
    ...(orderBy !== "started_at" && { order_by: orderBy }),
    ...(!descending && { descending: "false" }),
    ...(skip > 0 && { skip: String(skip) }),
  };
  const { data, isLoading, isPlaceholderData, error, refetch } = useQuery({
    queryKey: qk.runs.feed(org, user, params),
    queryFn: () =>
      apiClient.get<{
        items: ActivityItem[];
        total: number;
        background_left_out?: RunsLeftOut | null;
      }>("/runs/feed", { params }),
    enabled,
    ...DASHBOARD_FRESHNESS,
  });
  const rows = useMemo<ActivityRow[]>(
    () => data?.items.map((item) => (item.kind === "run" ? item.run : item.call)) ?? [],
    [data],
  );
  return {
    rows,
    total: data?.total ?? 0,
    backgroundLeftOut: data?.background_left_out,
    isStale: isPlaceholderData,
    isLoading,
    error,
    refetch,
  };
}

/**
 * The rows Activity lists under its filters, asked once by the table and once by the
 * count on its tab so that the two cannot disagree.
 *
 * Unnarrowed, they are runs beside model calls. An agent, or a filter that describes a
 * run, lists runs alone.
 */
export function useActivityRows(
  agentId: string | null,
  filters: RunFilters,
  period: Period,
  {
    platformWorkShown,
    delegatedShown,
    enabled = true,
    ...order
  }: {
    platformWorkShown: boolean;
    delegatedShown: boolean;
    enabled?: boolean;
    orderBy?: RunSortKey;
    descending?: boolean;
    skip?: number;
  },
) {
  const operation = agentId === null ? typeOperation(filters.type) : undefined;
  const showsCalls = agentId === null && (operation !== undefined || !isNarrowed(filters));
  const query = activityQuery(filters, period, platformWorkShown, delegatedShown);
  const feed = useActivityFeed({
    startedFrom: periodStart(period),
    startedTo: periodEnd(period),
    operation,
    includeBackground: query.includeBackground,
    ...order,
    enabled: enabled && showsCalls,
  });
  const { runs, ...answer } = useRuns(agentId ?? undefined, {
    ...query,
    ...order,
    enabled: enabled && !showsCalls,
  });
  const history = { ...answer, rows: runs as ActivityRow[] };
  const [asked, before] = showsCalls ? [feed, history] : [history, feed];
  // The two answer apart, so the rows of one stay, marked as old, until the other's arrive.
  const held = asked.isLoading && before.total > 0;
  return {
    ...asked,
    ...(held && {
      rows: before.rows,
      total: before.total,
      backgroundLeftOut: before.backgroundLeftOut,
      isStale: true,
      isLoading: false,
    }),
    operation,
    showsCalls,
    query,
  };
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
