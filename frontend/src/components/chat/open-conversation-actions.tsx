"use client";

import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import {
  Archive,
  ArchiveRestore,
  ChevronDown,
  Ellipsis,
  Pencil,
  Share2,
  Star,
  Trash2,
  type LucideIcon,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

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
import { NativeDisclosure } from "@/components/ui/native-disclosure";
import { useConversations } from "@/hooks";
import { BOARD_COLUMNS, useSetWorkStatus } from "@/hooks/use-conversation-board";
import { cn } from "@/lib/utils";
import { conversationRemoval, REMOVAL_UNDO_MS, useRemovalStore } from "@/stores/removal-store";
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
 * The conversation's action tiles on desktop and a short list on phones.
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
  const tUi = useTranslations("ui");
  const remove = useRemovalStore((state) => state.remove);
  const undo = useRemovalStore((state) => state.undo);
  const favourite = conversation.is_favourite === true;
  const setStatus = useSetWorkStatus();
  const status = conversation.work_status ?? null;
  const grid = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(!phone);
  // One row only while no name has to break; measured, because the names are
  // translated and a fixed breakpoint would be right for one language.
  useLayoutEffect(() => {
    const element = grid.current;
    if (phone || !element) return;
    // Always measured as one row of unbroken names, whatever is drawn now.
    const measure = () => {
      const drawn = element.dataset.columns;
      element.dataset.columns = "6";
      element.dataset.measuring = "true";
      const labels = element.querySelectorAll<HTMLElement>("[data-tile-label]");
      const fits = Array.from(labels).every((label) => label.scrollWidth <= label.clientWidth);
      if (drawn !== undefined) element.dataset.columns = drawn;
      delete element.dataset.measuring;
      setWide(fits);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [phone, status, conversation.is_archived, conversation.project_id]);

  const act = (run: () => void) => () => {
    onDone?.();
    run();
  };
  // Its row may be out of sight, on a phone or with the list closed: undone from here too.
  const removeConversation = () => {
    const key = conversationRemoval(conversation.id);
    remove(key, () => deleteConversation(conversation.id));
    toast(tUi("removedNamed", { name: conversation.title || t("newConversation") }), {
      duration: REMOVAL_UNDO_MS,
      action: { label: tUi("undoRemoval"), onClick: () => undo(key) },
    });
  };
  const statusName = status ? t(`workStatus.${status}`) : t("workStatus.label");

  const rename = <Tile icon={Pencil} label={t("rename")} onClick={act(onRename)} />;
  // The project's access settings govern its chats.
  const share = !conversation.project_id && (
    <Tile icon={Share2} label={t("share")} onClick={act(onShare)} />
  );
  const statusAction = (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={status ? t("workStatus.mark", { status: statusName }) : statusName}
          className="chat-conversation-action"
        >
          <WorkStatusIcon status={status} className="chat-conversation-action-icon" />
          <span data-tile-label>{statusName}</span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align={phone ? "start" : "center"}>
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
  );
  const management = (
    <>
      <Tile
        icon={Star}
        iconClassName={favourite ? "text-warning fill-current" : undefined}
        label={t("favourite")}
        pressed={favourite}
        onClick={act(() => void setFavourite(conversation.id, !favourite))}
      />
      {conversation.is_archived ? (
        <Tile
          icon={ArchiveRestore}
          label={t("restore")}
          onClick={act(() => void unarchiveConversation(conversation.id))}
        />
      ) : (
        <Tile
          icon={Archive}
          label={t("archive")}
          onClick={act(() => void archiveConversation(conversation.id))}
        />
      )}
      <Tile icon={Trash2} label={t("delete")} destructive onClick={act(removeConversation)} />
    </>
  );

  if (phone) {
    return (
      <div data-open-conversation-actions className="chat-conversation-actions-sheet">
        {share}
        {statusAction}
        <NativeDisclosure className="chat-settings-section">
          <summary data-plain>
            <Ellipsis className="size-4" aria-hidden />
            <span>{t("controls.moreActions")}</span>
            <ChevronDown className="chat-settings-chevron size-3.5" aria-hidden />
          </summary>
          <div className="chat-settings-section-body">
            {rename}
            {management}
          </div>
        </NativeDisclosure>
      </div>
    );
  }

  return (
    <div
      ref={grid}
      data-open-conversation-actions
      data-columns={wide ? 6 : 3}
      className="chat-conversation-actions"
    >
      {rename}
      {share}
      {statusAction}
      {management}
    </div>
  );
}

function Tile({
  icon: Icon,
  iconClassName,
  label,
  onClick,
  pressed,
  destructive = false,
}: {
  icon: LucideIcon;
  iconClassName?: string;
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
      <Icon aria-hidden className={cn("chat-conversation-action-icon", iconClassName)} />
      <span data-tile-label>{label}</span>
    </button>
  );
}
