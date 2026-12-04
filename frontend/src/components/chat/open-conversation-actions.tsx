"use client";

import { useState, type ReactNode } from "react";
import {
  Archive,
  ArchiveRestore,
  ChevronRight,
  Pencil,
  Share2,
  Star,
  Trash2,
  type LucideIcon,
} from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { ActionSheetGroup } from "@/components/ui/action-sheet";
import { MENU_BUTTON_HOVER, MENU_ROW } from "@/components/ui/control-styles";
import { useConversations } from "@/hooks";
import { BOARD_COLUMNS, useSetWorkStatus } from "@/hooks/use-conversation-board";
import { cn } from "@/lib/utils";
import type { Conversation, WorkStatus } from "@/types";
import { RenameConversationForm } from "./conversation-sidebar";
import { ShareDialog } from "./share-dialog";
import { WorkStatusIcon } from "./work-status";

/**
 * The rename and share dialogs of the open conversation, held by the chat rather
 * than by the menu that opens them: the menu closes as a dialog opens, and a
 * dialog inside it would close with it.
 */
export function useOpenConversationDialogs(conversation: Conversation | null): {
  rename: () => void;
  share: () => void;
  dialogs: ReactNode;
} {
  const t = useTranslations("chat");
  const { renameConversation } = useConversations();
  const [renaming, setRenaming] = useState(false);
  const [title, setTitle] = useState("");
  const [sharing, setSharing] = useState(false);
  const original = conversation?.title ?? "";

  const submit = () => {
    const next = title.trim();
    if (conversation && next && next !== original.trim())
      void renameConversation(conversation.id, next);
    setRenaming(false);
  };

  return {
    rename: () => {
      setTitle(original);
      setRenaming(true);
    },
    share: () => setSharing(true),
    dialogs: conversation && (
      <>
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
              originalTitle={original}
              onChange={setTitle}
              onCancel={() => setRenaming(false)}
              onSubmit={submit}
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
      </>
    ),
  };
}

/**
 * What can be done to the open conversation, from the chat itself: the same
 * list, in the same order, as the menu on its row in the chat list - so the
 * two never teach different things. On a phone the rows are an action sheet's
 * groups, Delete in a group of its own.
 *
 * The reader's own conversations only; a shared one is left from the list.
 */
export function OpenConversationActions({
  conversation,
  onRename,
  onShare,
  onDone,
  phone = false,
}: {
  conversation: Conversation;
  onRename: () => void;
  onShare: () => void;
  /** Called as an action runs, so the panel holding these can close. */
  onDone?: () => void;
  phone?: boolean;
}) {
  const t = useTranslations("chat");
  const { setFavourite, archiveConversation, unarchiveConversation, deleteConversation } =
    useConversations();
  const favourite = conversation.is_favourite === true;
  const setStatus = useSetWorkStatus();
  const status = conversation.work_status ?? null;
  const act = (run: () => void) => () => {
    onDone?.();
    run();
  };
  const row = (icon: ReactNode, label: string, onClick: () => void, destructive = false) => (
    <Row phone={phone} icon={icon} label={label} onClick={onClick} destructive={destructive} />
  );
  const glyph = (Glyph: LucideIcon, className?: string) => (
    <Glyph aria-hidden className={cn(phone ? "size-5" : "size-4", "shrink-0", className)} />
  );

  const actions = (
    <>
      {row(glyph(Pencil, "text-muted-foreground"), t("rename"), act(onRename))}
      {/* Not for a project's chat: who reads it is the project's to say. */}
      {!conversation.project_id &&
        row(glyph(Share2, "text-muted-foreground"), t("share"), act(onShare))}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button type="button" className={rowClass(phone)}>
            <WorkStatusIcon status={status} className={phone ? "size-5" : undefined} />
            <span className="min-w-0 flex-1">{t("workStatus.label")}</span>
            <ChevronRight aria-hidden className="text-muted-foreground size-4 shrink-0" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent side={phone ? "bottom" : "right"} align="start">
          <DropdownMenuRadioGroup
            value={status ?? "none"}
            onValueChange={(next) => {
              setStatus.mutate({
                id: conversation.id,
                status: next === "none" ? null : (next as WorkStatus),
              });
              onDone?.();
            }}
          >
            {BOARD_COLUMNS.map((column) => (
              <DropdownMenuRadioItem key={column} value={column} indicator="check">
                <WorkStatusIcon status={column === "none" ? null : column} />
                {t(`workStatus.${column}`)}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      {row(
        glyph(Star, favourite ? "text-warning fill-current" : "text-muted-foreground"),
        favourite ? t("unfavourite") : t("favourite"),
        act(() => void setFavourite(conversation.id, !favourite)),
      )}
      {conversation.is_archived
        ? row(
            glyph(ArchiveRestore, "text-muted-foreground"),
            t("restore"),
            act(() => void unarchiveConversation(conversation.id)),
          )
        : row(
            glyph(Archive, "text-muted-foreground"),
            t("archive"),
            act(() => void archiveConversation(conversation.id)),
          )}
    </>
  );
  const remove = row(
    glyph(Trash2),
    t("delete"),
    act(() => void deleteConversation(conversation.id)),
    true,
  );

  if (phone)
    return (
      <div data-open-conversation-actions className="flex flex-col gap-3">
        <ActionSheetGroup>{actions}</ActionSheetGroup>
        <ActionSheetGroup>{remove}</ActionSheetGroup>
      </div>
    );
  return (
    <div data-open-conversation-actions className="chat-conversation-actions">
      {actions}
      <div role="separator" className="chat-conversation-separator" />
      {remove}
    </div>
  );
}

function rowClass(phone: boolean): string {
  return phone
    ? "active:bg-foreground/[0.04] flex min-h-14 w-full items-center gap-3 px-4 text-left text-base outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
    : cn(
        MENU_ROW,
        MENU_BUTTON_HOVER,
        "focus-visible:ring-ring data-[state=open]:bg-foreground/[0.09] w-full text-left focus-visible:ring-2 focus-visible:ring-inset",
      );
}

function Row({
  phone,
  icon,
  label,
  onClick,
  destructive,
}: {
  phone: boolean;
  icon: ReactNode;
  label: string;
  onClick: () => void;
  destructive: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(rowClass(phone), destructive && "text-destructive-ink")}
    >
      {icon}
      <span className="min-w-0 flex-1">{label}</span>
    </button>
  );
}
