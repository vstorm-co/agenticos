"use client";

import { useCallback } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { apiClient } from "@/lib/api-client";
import { getErrorMessage } from "@/lib/api-error";
import { qk } from "@/lib/query-keys";
import type { Agent, AgentDetail, AgentVersionDetail } from "@/types/agents";

/**
 * Bring the open conversation up to date with its agent, without leaving it.
 *
 * The server attaches an agent's tools and skills anew on every message, so there
 * is no session to restart. Two things still hide a new one: the model trusts its
 * own earlier "I have no such tool", which `onReload` has the next message correct,
 * and a server added to the draft is not in the version a chat runs until somebody
 * publishes it - which only an editor can see, so an editor is told.
 */
export function useReloadConversation(agent: Agent | undefined, onReload: () => void) {
  const t = useTranslations("chat.reload");
  const tErrors = useTranslations("errors");
  const queryClient = useQueryClient();
  const router = useRouter();

  return useCallback(async () => {
    onReload();
    try {
      if (agent && (await hasUnpublishedChanges(agent))) {
        toast.warning(t("unpublished"), {
          description: t("unpublishedDetail", { agent: agent.name }),
          action: { label: t("openAgent"), onClick: () => router.push(`/agents/${agent.id}`) },
        });
        return;
      }
      toast.success(t("done"), { description: t("doneDetail") });
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    } finally {
      // After the check, whose own read of the agent this would cancel.
      void queryClient.invalidateQueries({ queryKey: qk.agents.all() });
    }

    async function hasUnpublishedChanges({ id, can_edit, can_view_configuration }: Agent) {
      if (!can_edit || !can_view_configuration) return false;
      const detail = await queryClient.fetchQuery({
        queryKey: qk.agents.detail(id),
        queryFn: () => apiClient.get<AgentDetail>(`/agents/${id}`),
        staleTime: 0,
      });
      const live = detail.current_version_id;
      if (!live) return false;
      const version = await queryClient.fetchQuery({
        queryKey: qk.agents.version(id, live),
        queryFn: () => apiClient.get<AgentVersionDetail>(`/agents/${id}/versions/${live}`),
        staleTime: Infinity,
      });
      const { specText } = await import("@/components/agents/version-history");
      return specText(detail.draft_spec) !== specText(version.spec);
    }
  }, [agent, onReload, queryClient, router, t, tErrors]);
}
