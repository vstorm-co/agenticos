"use client";

import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";

import { useProjectFolder } from "@/hooks/use-project-folder";
import { useShell } from "@/hooks/use-shell";
import { isDesktopShell } from "@/lib/desktop/shell";
import { useWorkOnStore } from "@/stores/work-on-store";
import { CreateProjectDialog } from "@/components/projects/create-project-dialog";
import { ProjectPickerDialog } from "@/components/projects/project-picker-dialog";
import { useProjectOfConversation } from "@/hooks/use-projects";
import { getProject } from "@/lib/projects-api";
import { qk } from "@/lib/query-keys";
import { useAgentSelectionStore, useConversationStore } from "@/stores";
import type { Project } from "@/types/projects";
import { ProjectPanel } from "./project-panel";

/** The project a chat is in, as the composer's `+` names it. */
export interface ChatProject {
  backend: "service" | "state";
  id: string;
  name: string;
}

/**
 * The project a chat is in, or the one a new chat will start in (#3959).
 *
 * Before the first message it is a choice - picked from the `+`, or arriving as
 * `?project=` from a project's New chat. Once the chat exists it is a fact. It
 * is named in the `+` menu rather than on the composer: context for the chat,
 * not something to read past on every message.
 */
export function useChatProject(
  conversationId: string | null,
  /** False where the chat cannot be in a project: a Builder test, an agent's own page. */
  enabled = true,
): ChatProject | null {
  const stored = useConversationStore((state) => state.pendingProjectId);
  const pending = enabled ? stored : null;
  const setPending = useConversationStore((state) => state.setPendingProjectId);

  const { data: started } = useProjectOfConversation(enabled ? conversationId : null);
  const projectId = conversationId === null ? pending : (started ?? null);

  const shell = useShell();
  const local = useProjectFolder(projectId);
  const { data: project, isError: unreadable } = useQuery({
    queryKey: qk.projects.detail(projectId ?? ""),
    queryFn: () => getProject(projectId as string),
    enabled: projectId !== null,
    retry: false,
  });

  // A choice that cannot be read - a deleted project, one no longer shared, a
  // mangled link - is dropped: kept, every first message was refused for it.
  useEffect(() => {
    if (conversationId === null && pending !== null && unreadable) setPending(null);
  }, [conversationId, pending, unreadable, setPending]);
  useEffect(() => {
    if (!enabled || conversationId !== null || !isDesktopShell(shell) || !local.available) return;
    if (pending === null) {
      useWorkOnStore.getState().applyProject(null, null);
    } else if (local.scopeKey !== null) {
      // This personal preference is independent of metadata loading. The server
      // still checks project access before starting any local operation.
      useWorkOnStore.getState().applyProject(local.scopeKey, local.target);
    }
  }, [enabled, conversationId, shell, local.available, local.scopeKey, local.target, pending]);

  return projectId !== null && project
    ? { id: project.id, name: project.name, backend: project.backend }
    : null;
}

/** Which project a new chat starts in; picking one hands the chat to its default agent. */
function usePendingProject() {
  const pending = useConversationStore((state) => state.pendingProjectId);
  const setPending = useConversationStore((state) => state.setPendingProjectId);
  const selectAgent = useAgentSelectionStore((state) => state.select);
  const pick = (picked: Project | null) => {
    setPending(picked?.id ?? null);
    if (picked?.default_agent_id) selectAgent(picked.default_agent_id);
  };
  return { pending, pick };
}

/** Which of a new chat's project dialogs is open: choosing one, or making one. */
export type ProjectDialog = "pick" | "create";

/** The dialogs the `+` opens for a new chat's project: a phone's picker, and a new one. */
export function ChatProjectPicker({
  open,
  onOpenChange,
}: {
  open: ProjectDialog | null;
  onOpenChange: (open: ProjectDialog | null) => void;
}) {
  const { pending, pick } = usePendingProject();
  return (
    <>
      <ProjectPickerDialog
        open={open === "pick"}
        onOpenChange={(next) => onOpenChange(next ? "pick" : null)}
        selectedId={pending}
        onPick={pick}
      />
      <CreateProjectDialog
        open={open === "create"}
        onOpenChange={(next) => onOpenChange(next ? "create" : null)}
        onCreated={(project) => {
          pick(project);
          onOpenChange(null);
        }}
      />
    </>
  );
}

/** The same choice beside the `+` menu at a desk, with nothing covering the chat. */
export function ChatProjectPanel({
  onClose,
  onCreate,
}: {
  onClose: () => void;
  onCreate: () => void;
}) {
  const { pending, pick } = usePendingProject();
  return (
    <ProjectPanel
      selectedId={pending}
      onPick={(project) => {
        pick(project);
        onClose();
      }}
      onCreate={() => {
        onClose();
        onCreate();
      }}
    />
  );
}
