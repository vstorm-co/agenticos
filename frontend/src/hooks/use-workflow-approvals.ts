"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import {
  decideWorkflowApproval,
  listDecidedWorkflowApprovals,
  listRunWorkflowApprovals,
  listWorkflowApprovals,
} from "@/lib/workflows/approvals-api";

/**
 * The requests workflow steps are waiting on, and deciding one.
 *
 * Read again every half minute like the tool approvals queue, since a step
 * asks whenever its run reaches it. A decision refreshes every workflow read -
 * the run it wakes is on some other page's screen too.
 */
export function useWorkflowApprovals(options?: { enabled?: boolean; skip?: number }) {
  const skip = options?.skip ?? 0;
  const { data, isLoading, isFetched, isFetching, error, refetch } = useQuery({
    queryKey: qk.workflows.approvals(skip),
    queryFn: () => listWorkflowApprovals(skip),
    refetchInterval: 30_000,
    enabled: options?.enabled ?? true,
    // Activity can mount a second observer to show the failure. Let that
    // observer draw the error instead of reopening the failed request.
    retryOnMount: false,
  });
  const decide = useDecideWorkflowApproval();
  return {
    approvals: data?.items ?? [],
    total: data?.total ?? 0,
    isLoading,
    isFetched,
    isFetching,
    error,
    refetch,
    decide,
  };
}

/**
 * The requests one workflow run's steps are waiting on, for its run page (#3938).
 *
 * Read only while a step waits on an approval, and again every fifteen seconds
 * while the page watches a live run.
 */
export function useRunWorkflowApprovals(workflowRunId: string, options?: { enabled?: boolean }) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.workflows.runApprovals(workflowRunId),
    queryFn: () => listRunWorkflowApprovals(workflowRunId),
    refetchInterval: 15_000,
    enabled: options?.enabled ?? true,
  });
  return { approvals: data?.items ?? [], isLoading, error, refetch };
}

export function useDecideWorkflowApproval() {
  const t = useTranslations("pages.runs");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      approved,
      final,
      choice,
      note,
    }: {
      id: string;
      approved: boolean;
      final?: string;
      choice?: string;
      note?: string;
    }) => decideWorkflowApproval(id, approved, final, choice, note),
    onSuccess: async (approval) => {
      await queryClient.invalidateQueries({ queryKey: qk.workflows.all() });
      toast.success(approval.status === "approved" ? t("decisionApproved") : t("decisionRejected"));
    },
    onError: (failure) => toast.error(getErrorMessage(failure, tErrors)),
  });
}

/**
 * What workflow steps' requests were decided or lapsed in a window, newest first.
 *
 * Its own query, as the tool approvals' record is: a decision refreshes the
 * queue at once and the record moves with the window.
 */
export function useWorkflowApprovalHistory(
  range: { from: string; to: string },
  options?: { enabled?: boolean },
) {
  const { data, isLoading, isFetched, isFetching, error, refetch } = useQuery({
    queryKey: qk.workflows.approvalHistory(range.from, range.to),
    queryFn: () => listDecidedWorkflowApprovals(range),
    enabled: options?.enabled ?? true,
    retryOnMount: false,
  });
  return {
    approvals: data?.items ?? [],
    total: data?.total ?? 0,
    isLoading,
    isFetched,
    isFetching,
    error,
    refetch,
  };
}
