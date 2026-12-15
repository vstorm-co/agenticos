"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { usePermissions } from "@/hooks/use-permissions";
import { getErrorMessage } from "@/lib/api-error";
import { HANDS_OVER_ANY, transferOwner, type OwnedKind, type OwnerTarget } from "@/lib/ownership";
import { qk } from "@/lib/query-keys";

/** What each kind's own lists and pages read, refreshed once it changed hands. */
const KIND_KEYS: Record<OwnedKind, () => readonly string[]> = {
  agent: qk.agents.all,
  workflow: qk.workflows.all,
  collection: qk.kb.all,
  skill: qk.skills.all,
  dataset: qk.datasets.all,
  routine: qk.triggers.all,
  eval_suite: qk.evalSuites.all,
};

interface HandOver {
  userId: string;
  keepPreviousOwner: boolean;
}

/**
 * Hand one thing to another member, with Undo for a caller who may hand over anybody's:
 * an owner who gave theirs away can no longer take it back, so they are not offered it.
 * Undo hands it back to `ownerId` without leaving the mistaken recipient a grant; it
 * does not turn a routine's "Run as me" back on, which only its creator can.
 */
export function useTransferOwner(target: OwnerTarget, ownerId: string | null) {
  const t = useTranslations("ownership");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const { scopeOf } = usePermissions();
  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: qk.sharing.all() }),
      queryClient.invalidateQueries({ queryKey: KIND_KEYS[target.kind]() }),
      queryClient.invalidateQueries({ queryKey: qk.housekeeping.everywhere() }),
    ]);

  const mutation = useMutation({
    mutationFn: ({ userId, keepPreviousOwner }: HandOver) =>
      transferOwner(target, userId, keepPreviousOwner),
    onSuccess: refresh,
  });

  // A plain call rather than the mutation: the dialog has closed by the time Undo is clicked.
  const undo =
    ownerId !== null && scopeOf(HANDS_OVER_ANY[target.kind]) === "all"
      ? () =>
          transferOwner(target, ownerId, false)
            .then(refresh)
            .then(
              () => toast.success(t("handedBack", { kind: target.kind })),
              (error: unknown) => toast.error(getErrorMessage(error, tErrors)),
            )
      : null;

  /** Send it; `onDone` runs once the server took it, and a refusal stays on `error`. */
  function handOver(input: HandOver & { name: string }, onDone: () => void) {
    mutation.mutate(input, {
      onSuccess: () => {
        onDone();
        toast.success(t("handedOver", { name: input.name }), {
          action: undo === null ? undefined : { label: t("undo"), onClick: () => void undo() },
        });
      },
    });
  }

  return {
    handOver,
    pending: mutation.isPending,
    error: mutation.error,
    reset: mutation.reset,
  };
}
