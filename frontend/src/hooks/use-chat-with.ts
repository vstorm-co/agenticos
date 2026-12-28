"use client";

import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";

import { getProject } from "@/lib/projects-api";
import { qk } from "@/lib/query-keys";
import { setUrlParam } from "@/lib/utils";
import { turnChat } from "@/lib/page-swap";
import { useAgentSelectionStore, useAuthStore, useConversationStore, useOrgStore } from "@/stores";
import type { Organization } from "@/types";
import { useConversations } from "@/hooks/use-conversations";
import { serverFallbackOrg } from "@/hooks/use-organizations";

/**
 * Explicit new-chat links from projects, the desktop shell, and pinned agents.
 * Plain /chat resumes the open thread. Handle requests at the route so they
 * work while the chat is mounted, including when its composer is unavailable.
 */
export function useChatWith(): void {
  const params = useSearchParams();
  const agentId = params.get("with");
  const projectId = params.get("project") || null;
  const request = params.get("new");
  const select = useAgentSelectionStore((state) => state.select);
  const conversationApi = useConversationStore.useApi();
  const queryClient = useQueryClient();
  const { startNewChat } = useConversations();
  const consumed = useRef<string | null>(null);

  useEffect(() => {
    const key = projectId ? `project:${projectId}` : request || agentId;
    if (!key) {
      consumed.current = null;
      return;
    }
    if (consumed.current === key) return;
    consumed.current = key;
    const open = () => {
      void startNewChat(projectId);
      if (request) setUrlParam("new", null);
      if (agentId) setUrlParam("with", null);
      if (projectId === null) {
        if (agentId) select(agentId);
        return;
      }
      setUrlParam("project", null);

      // The lookup can finish after the user has moved on to another draft or chat.
      const { composerFocusRequest } = conversationApi.getState();
      const account = useAuthStore.getState().user?.id;
      const fallbackTenant = () => {
        const orgs = queryClient.getQueryData<Organization[]>(qk.organizations.list());
        return serverFallbackOrg(orgs ?? [])?.id ?? null;
      };
      const startedIn = useOrgStore.getState().activeOrgId ?? fallbackTenant();
      const stillDraft = () => {
        const draft = conversationApi.getState();
        // A request without an explicit organization uses the backend fallback,
        // which the organization list may only identify after the request starts.
        const fallback = fallbackTenant();
        const currentTenant = useOrgStore.getState().activeOrgId ?? fallback;
        return (
          useAuthStore.getState().user?.id === account &&
          currentTenant === (startedIn ?? fallback) &&
          draft.composerFocusRequest === composerFocusRequest &&
          draft.currentConversationId === null &&
          draft.pendingProjectId === projectId
        );
      };

      void queryClient
        .fetchQuery({
          queryKey: qk.projects.detail(projectId),
          queryFn: () => getProject(projectId),
          retry: false,
        })
        .then(
          (project) => {
            if (project.default_agent_id && stillDraft()) select(project.default_agent_id);
          },
          () => {
            if (stillDraft()) conversationApi.getState().setPendingProjectId(null);
          },
        );
    };
    void turnChat(open);
  }, [request, agentId, projectId, select, startNewChat, conversationApi, queryClient]);
}
