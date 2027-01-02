"use client";

import { useInfiniteQuery } from "@tanstack/react-query";

import { asFirstPage, readThrough } from "@/lib/offline/device-cache";
import { qk } from "@/lib/query-keys";
import { listWaitingWorkflowQuestions } from "@/lib/workflows/runs-api";

export function useWaitingWorkflowQuestions() {
  const query = useInfiniteQuery({
    queryKey: qk.workflows.waitingQuestions(),
    queryFn: (context) => {
      const ask = () => listWaitingWorkflowQuestions(context.pageParam, context.signal);
      if (context.pageParam > 0) return ask();
      return readThrough("inbox:workflow-questions", ask, {
        showFirst: asFirstPage(context),
      });
    },
    networkMode: "offlineFirst",
    initialPageParam: 0,
    getNextPageParam: (last, _pages, offset) => {
      const next = offset + last.items.length;
      return last.items.length > 0 && next < last.total ? next : undefined;
    },
    refetchInterval: 30_000,
  });
  return {
    ...query,
    count: query.data?.pages[0]?.total ?? 0,
    items: query.data?.pages.flatMap((page) => page.items) ?? [],
  };
}
