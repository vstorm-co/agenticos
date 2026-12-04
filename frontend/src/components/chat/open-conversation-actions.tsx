"use client";

import { useState, type ReactNode } from "react";
import { Archive, ArchiveRestore, Pencil, Share2, Star, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui";
import { useConversations } from "@/hooks";
import { cn } from "@/lib/utils";
import type { Conversation } from "@/types";
import { RenameConversationForm } from "./conversation-sidebar";
import { ShareDialog } from "./share-dialog";

/**
 * What can be done to the open conversation, from the chat itself: on a phone
 * the list that offers the same actions per row is a sheet away, and finding
 * the open thread in it to share or rename it was a detour.
 *
 * The reader's own conversations only; a shared one is left from the list.
 */
export function OpenConversationActions({
  conversation,
  onDone,
}: {
  conversation: Conversation;
  /** Called once an action has run, so the panel holding these can close. */
  onDone?: () => void;
}) {
  const t = useTranslations("chat");
  const {
    renameConversation,
    setFavourite,
    archiveConversation,
    unarchiveConversation,
    deleteConversation,
  } = useConversations();
  const [renaming, setRenaming] = useState(false);
  const [title, setTitle] = useState(conversation.title ?? "");
  const [sharing, setSharing] = useState(false);
  const favourite = conversation.is_favourite === true;

  const rename = () => {
    const next = title.trim();
    if (next && next !== (conversation.title ?? "").trim())
      void renameConversation(conversation.id, next);
    setRenaming(false);
    onDone?.();
  };

  return (
    <div data-open-conversation-actions className="chat-conversation-actions">
      {/* Not for a project's chat: who reads it is the project's to say. */}
      {!conversation.project_id && (
        <Action icon={<Share2 />} label={t("share")} onClick={() => setSharing(true)} />
      )}
      <Action
        icon={<Pencil />}
        label={t("rename")}
        onClick={() => {
          setTitle(conversation.title ?? "");
          setRenaming(true);
        }}
      />
      <Action
        icon={<Star className={cn(favourite && "text-warning fill-current")} />}
        label={favourite ? t("unfavourite") : t("favourite")}
        pressed={favourite}
        onClick={() => void setFavourite(conversation.id, !favourite)}
      />
      {conversation.is_archived ? (
        <Action
          icon={<ArchiveRestore />}
          label={t("restore")}
          onClick={() => {
            void unarchiveConversation(conversation.id);
            onDone?.();
          }}
        />
      ) : (
        <Action
          icon={<Archive />}
          label={t("archive")}
          onClick={() => {
            void archiveConversation(conversation.id);
            onDone?.();
          }}
        />
      )}
      <Action
        icon={<Trash2 />}
        label={t("delete")}
        destructive
        onClick={() => {
          void deleteConversation(conversation.id);
          onDone?.();
        }}
      />
      <Dialog open={renaming} onOpenChange={setRenaming}>
        <DialogContent
          mobilePresentation="sheet"
          className="sm:max-w-sm"
          aria-describedby={undefined}
        >
          <DialogHeader>
            <DialogTitle>{t("rename")}</DialogTitle>
          </DialogHeader>
          <RenameConversationForm
            value={title}
            originalTitle={conversation.title ?? ""}
            onChange={setTitle}
            onCancel={() => setRenaming(false)}
            onSubmit={rename}
          />
        </DialogContent>
      </Dialog>
      {sharing && (
        <ShareDialog
          conversationId={conversation.id}
          open
          onOpenChange={(open) => {
            if (!open) setSharing(false);
          }}
        />
      )}
    </div>
  );
}

function Action({
  icon,
  label,
  onClick,
  pressed,
  destructive = false,
}: {
  icon: ReactNode;
  label: string;
  onClick: () => void;
  pressed?: boolean;
  destructive?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={pressed}
      className={cn("chat-conversation-action", destructive && "text-destructive-ink")}
    >
      {icon}
      <span>{label}</span>
    </button>
  );
}
