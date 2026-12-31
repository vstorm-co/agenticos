"use client";

import type { ReactNode } from "react";

import { useChatWorkspace } from "./chat-workspace-context";

/**
 * The face and name over an agent's answer, which open the panel beside the chat
 * about that agent. Where a chat has no such panel they are only a face and a name.
 */
export function AgentPanelButton({ agentId, children }: { agentId: string; children: ReactNode }) {
  const workspace = useChatWorkspace();
  if (!workspace?.shared) return children;
  const open = workspace.activePanel === "files" && workspace.shownAgent === agentId;
  return (
    <button
      type="button"
      data-agent-panel
      aria-expanded={open}
      onClick={(event) =>
        open ? workspace.close() : workspace.showAgent(agentId, event.currentTarget)
      }
      className="hover:[&>span]:text-foreground focus-visible:ring-ring touch-hit flex min-w-0 items-center gap-2 rounded-full pe-2 text-start outline-none focus-visible:ring-2 [&>span]:transition-colors"
    >
      {children}
    </button>
  );
}
