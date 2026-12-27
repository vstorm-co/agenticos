"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import {
  checkSkillGitHub,
  getGitHubFileDiff,
  getSkillGitHub,
  listGitHubAttention,
  publishSkillGitHub,
  setSkillGitHubAutoPublish,
  unlinkSkillGitHub,
} from "@/lib/skill-github-api";
import type { Skill } from "@/types/providers";

/** What a linked skill follows on GitHub, and the update waiting on it. */
export function useSkillGitHub(skillId: string) {
  const { data, error, refetch } = useQuery({
    queryKey: qk.skills.github(skillId),
    queryFn: () => getSkillGitHub(skillId),
  });
  return { github: data, error, refetch };
}

/** The skills that follow GitHub and wait for somebody, of all the reader may see. */
export function useGitHubAttention() {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: qk.skills.githubAttention(),
    queryFn: listGitHubAttention,
  });
  return { skills: data?.items ?? [], total: data?.total ?? 0, isLoading, error, refetch };
}

/** One file of the waiting update beside the published one. */
export function useGitHubFileDiff(skillId: string, commitSha: string, name: string) {
  const { data, error } = useQuery({
    queryKey: qk.skills.githubFile(skillId, commitSha, name),
    queryFn: () => getGitHubFileDiff(skillId, commitSha, name),
  });
  return { diff: data, error };
}

/**
 * Checking, publishing, letting updates publish by themselves, and unlinking.
 *
 * Each settles by reading the whole skill again, a refused one too: a refusal here
 * mostly means that another update waits now than the one on screen.
 */
export function useSkillGitHubWrites(skillId: string) {
  const queryClient = useQueryClient();
  const t = useTranslations("skills.github");
  const tErrors = useTranslations("errors");
  const settled = {
    onError: (failure: Error) => toast.error(getErrorMessage(failure, tErrors)),
    onSettled: async () => {
      await queryClient.cancelQueries({ queryKey: qk.skills.all() });
      await queryClient.invalidateQueries({ queryKey: qk.skills.all() });
    },
  };
  return {
    check: useMutation({ mutationFn: () => checkSkillGitHub(skillId), ...settled }),
    publish: useMutation({
      mutationFn: (commitSha: string) => publishSkillGitHub(skillId, commitSha),
      ...settled,
    }),
    autoPublish: useMutation({
      mutationFn: (enabled: boolean) => setSkillGitHubAutoPublish(skillId, enabled),
      ...settled,
    }),
    unlink: useMutation({
      mutationFn: () => unlinkSkillGitHub(skillId),
      ...settled,
      onSuccess: () => {
        // At once, so the panel is gone before its own read answers that nothing is linked.
        queryClient.setQueryData<Skill>(
          qk.skills.detail(skillId),
          (skill) => skill && { ...skill, github: null },
        );
        toast.success(t("unlink.done"));
      },
    }),
  };
}
