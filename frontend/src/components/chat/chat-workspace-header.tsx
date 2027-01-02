"use client";

import type { ReactNode } from "react";
import { MessagesSquare } from "lucide-react";
import { useTranslations } from "next-intl";

import { IconButton } from "@/components/ui";
import { ChatPanelHeader } from "./chat-panel-parts";
import { useRequiredChatWorkspace, type WorkspacePanel } from "./chat-workspace-context";

/**
 * The head of whatever stands beside the chat. Its home lists all there is to open;
 * everything opened from there leads back to it.
 */
export function ChatWorkspaceHeader({
  panel,
  title,
  subtitle,
  actions,
  onBack,
}: {
  panel: WorkspacePanel;
  /** Where one thing of a list leads back to, instead of the first page. */
  onBack?: () => void;
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  const t = useTranslations("chat");
  const workspace = useRequiredChatWorkspace();
  return (
    <ChatPanelHeader
      title={title}
      subtitle={subtitle}
      onBack={onBack ?? (panel === "files" ? undefined : workspace.openHome)}
      inner={onBack !== undefined}
      actions={
        <>
          {actions}
          {workspace.thread && (
            <IconButton
              className="size-8 shrink-0 max-md:size-11"
              aria-label={t("thread.back")}
              title={t("thread.back")}
              onClick={workspace.showThread}
            >
              <MessagesSquare />
            </IconButton>
          )}
        </>
      }
      closeLabel={t("workspace.close")}
      onClose={workspace.close}
    />
  );
}
