"use client";

import { useCallback, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useTranslations } from "next-intl";

import { getErrorMessage } from "@/lib/api-error";
import {
  correctClaim,
  getMyClaims,
  retractClaim,
  type DecisionEpisode,
  type MemoryClaimFilters,
  type MemoryClaimPage,
  type MemoryValue,
} from "@/lib/memory-api";
import { useChanged } from "./use-changed";
import { qk } from "@/lib/query-keys";
import { useOrgStore } from "@/stores";

interface UseMyClaimsResult {
  page: MemoryClaimPage | undefined;
  isLoading: boolean;
  error: unknown;
  skip: number;
  showPage: (skip: number) => void;
  /** Resolves true once the correction is saved, false when it was refused. */
  correct: (
    id: string,
    statement: string,
    effectiveFrom: string | null,
    episode?: DecisionEpisode,
    value?: MemoryValue,
  ) => Promise<boolean>;
  retract: (id: string) => Promise<boolean>;
}

/**
 * What is recorded about the caller in the active organization.
 *
 * Replaced and retracted claims come with the current ones, so a correction shows
 * what it replaced without a switch to find it. Keyed on the organization: the
 * same person has a different record in each tenant. A correction that fails is
 * reported, never swallowed - somebody who corrected a wrong fact and sees nothing
 * happen would believe it was fixed.
 */
export function useMyClaims(filters: MemoryClaimFilters = {}): UseMyClaimsResult {
  const queryClient = useQueryClient();
  const t = useTranslations("errors");
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const [skip, showPage] = useState(0);
  if (useChanged(JSON.stringify([activeOrgId, filters.q, filters.kind, filters.scope])))
    showPage(0);
  const { data, isLoading, error } = useQuery({
    queryKey: qk.memory.claims(activeOrgId ?? "current", true, skip, filters),
    queryFn: () => getMyClaims(true, skip, filters),
  });

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: qk.memory.all(activeOrgId ?? "current") });

  const correction = useMutation({
    mutationFn: (input: {
      id: string;
      statement: string;
      effectiveFrom: string | null;
      episode?: DecisionEpisode;
      value?: MemoryValue;
    }) => correctClaim(input.id, input.statement, input.effectiveFrom, input.episode, input.value),
    onSuccess: invalidate,
    onError: (cause) => toast.error(getErrorMessage(cause, t)),
  });

  const retraction = useMutation({
    mutationFn: (id: string) => retractClaim(id),
    onSuccess: invalidate,
    onError: (cause) => toast.error(getErrorMessage(cause, t)),
  });

  // Awaited, so the editor closes on a saved correction and stays open - with the
  // person's words in it - on a refused one. `onError` has already said why.
  const correct = useCallback(
    async (
      id: string,
      statement: string,
      effectiveFrom: string | null,
      episode?: DecisionEpisode,
      value?: MemoryValue,
    ) => {
      try {
        await correction.mutateAsync({
          id,
          statement,
          effectiveFrom,
          episode,
          value,
        });
        return true;
      } catch {
        return false;
      }
    },
    [correction],
  );

  const retract = useCallback(
    async (id: string) => {
      try {
        await retraction.mutateAsync(id);
        return true;
      } catch {
        return false;
      }
    },
    [retraction],
  );

  return { page: data, isLoading, error, skip, showPage, correct, retract };
}
