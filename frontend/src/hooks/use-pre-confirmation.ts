"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import {
  preConfirmationApi,
  routineSourcesRequired,
  type PreConfirmationStep,
} from "@/lib/pre-confirmation-api";
import { qk } from "@/lib/query-keys";

/** What the account set up before its address was confirmed, if anything. */
export function usePreConfirmation() {
  return useQuery({ queryKey: qk.preConfirmation.mine(), queryFn: preConfirmationApi.list });
}

/**
 * Turn an item back on, delete it, or close the review; the list is read again
 * after each. A routine refused until its sources are reviewed is left to the
 * caller, which shows where to review them.
 */
export function usePreConfirmationActions() {
  const t = useTranslations("preConfirmation");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const refetch = () => queryClient.invalidateQueries({ queryKey: qk.preConfirmation.mine() });

  const act = useMutation({
    mutationFn: (step: PreConfirmationStep) => preConfirmationApi.act(step),
    onSuccess: (_, step) => {
      toast.success(t(step.action === "resume" ? "resumed" : "deleted"));
    },
    onError: (error) => {
      if (!routineSourcesRequired(error)) toast.error(getErrorMessage(error, tErrors));
    },
    onSettled: refetch,
  });

  const dismiss = useMutation({
    mutationFn: preConfirmationApi.dismiss,
    onError: (error) => toast.error(getErrorMessage(error, tErrors)),
    onSettled: refetch,
  });

  return { act, dismiss };
}
