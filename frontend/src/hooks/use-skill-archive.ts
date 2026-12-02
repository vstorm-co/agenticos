"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import type { Skill, SkillArchiveImpact } from "@/types/providers";

/**
 * Who archiving a skill reaches and what it cancels, read while its confirmation is
 * open. Never cached: a session started a minute ago belongs in the count.
 */
export function useSkillArchiveImpact(skillId: string, enabled: boolean) {
  const { data, isFetching, error } = useQuery({
    queryKey: qk.skills.archiveImpact(skillId),
    queryFn: () => apiClient.get<SkillArchiveImpact>(`/skills/${skillId}/archive-impact`),
    enabled,
    staleTime: 0,
  });
  return {
    impact: data ?? null,
    /** A current answer is in hand: not a cached one being re-read, not a failure. */
    current: data !== undefined && !isFetching && error === null,
    failed: error !== null,
  };
}

/** Archive and restore a skill; every list and page that shows it is refreshed. */
export function useSkillArchive() {
  const queryClient = useQueryClient();
  const t = useTranslations("skills.archive");
  const tErrors = useTranslations("errors");
  const settle = (message: string) => async () => {
    await queryClient.invalidateQueries({ queryKey: qk.skills.all() });
    toast.success(message);
  };
  const onError = (error: unknown) => toast.error(getErrorMessage(error, tErrors));
  const archive = useMutation({
    mutationFn: (skillId: string) => apiClient.post<Skill>(`/skills/${skillId}/archive`),
    onSuccess: settle(t("archived")),
    onError,
  });
  const restore = useMutation({
    mutationFn: (skillId: string) => apiClient.post<Skill>(`/skills/${skillId}/unarchive`),
    onSuccess: settle(t("restored")),
    onError,
  });
  return { archive, restore };
}
