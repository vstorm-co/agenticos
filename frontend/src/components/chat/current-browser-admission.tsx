"use client";

import { useNow } from "next-intl";
import { createContext, useCallback, useContext, type ReactNode } from "react";
import { useConversationEnvironments } from "@/hooks/use-conversation-environments";
import type { EnvironmentExecutionTarget } from "@/lib/conversation-environments-api";
import { useChatWorkspace } from "./chat-workspace-context";

const CurrentBrowser = createContext<(() => void) | null>(null);

/** Passive, identity-scoped admission for transcript entries restored without live metadata. */
export function CurrentBrowserAdmissionProvider({
  conversationId,
  agentId,
  target = "agent",
  children,
}: {
  conversationId: string | null;
  agentId: string | null;
  target?: EnvironmentExecutionTarget;
  children: ReactNode;
}) {
  const workspace = useChatWorkspace();
  const now = useNow({ updateInterval: 1000 });
  const enabled = Boolean(
    conversationId &&
    agentId &&
    workspace?.shared &&
    workspace.environmentPanels.includes("browser"),
  );
  const openEnvironment = workspace?.openEnvironment;
  const openCurrent = useCallback(() => openEnvironment?.("browser"), [openEnvironment]);
  const query = useConversationEnvironments(conversationId, agentId, enabled, target);
  const ready =
    enabled &&
    !query.error &&
    query.items?.some(
      (item) =>
        item.kind === "browser" &&
        item.agent_id === agentId &&
        item.execution_target === target &&
        item.id !== null &&
        item.state === "ready" &&
        item.refusal === null &&
        (item.expires_at === null || Date.parse(item.expires_at) > now.getTime()),
    );
  return (
    <CurrentBrowser.Provider value={ready ? openCurrent : null}>{children}</CurrentBrowser.Provider>
  );
}

export function useCurrentBrowserAdmission() {
  return useContext(CurrentBrowser);
}
