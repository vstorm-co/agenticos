"use client";

import { useQuery } from "@tanstack/react-query";

import { qk } from "@/lib/query-keys";
import { listWorkflowLogs } from "@/lib/workflows/logs-api";
import type { LogQuery } from "@/lib/workflows/types";

/** How often a log that follows the newest run reads again, in milliseconds. */
const FOLLOW_INTERVAL_MS = 3000;

/**
 * A filtered page of a workflow's log. `error` is set when the request failed: not an empty
 * log. `follow` reads again every few seconds, for a view that tracks the newest run.
 */
export function useWorkflowLogs(query: LogQuery, options: { follow: boolean } = { follow: false }) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.workflows.logs(query),
    queryFn: () => listWorkflowLogs(query),
    placeholderData: (previous) => previous,
    refetchInterval: options.follow ? FOLLOW_INTERVAL_MS : false,
  });
  return { entries: data?.items ?? [], total: data?.total ?? 0, isLoading, error, refetch };
}
