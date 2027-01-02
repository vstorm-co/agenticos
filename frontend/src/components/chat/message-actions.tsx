"use client";

import { ReaderContext } from "./answer-reader";
import { useContext, useState, type ReactNode } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import {
  CheckCheck,
  Check,
  Copy,
  CornerUpLeft,
  DatabaseZap,
  GitBranch,
  MoreHorizontal,
  Pin,
  PinOff,
  EyeOff,
  Trash2,
  RefreshCw,
  ThumbsUp,
  Volume2,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { AddToDatasetDialog } from "@/components/datasets/add-to-dataset-dialog";
import type { AskedBefore } from "@/components/datasets/follows-on";
import { useCanAddToDataset } from "@/components/datasets/use-dataset-target";
import { ActionSheetButton, ActionSheetGroup } from "@/components/ui/action-sheet";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";

import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { removeRoomMessage } from "@/lib/rooms-api";
import { removeFromRoom } from "@/lib/room-removal";
import { cn } from "@/lib/utils";
import { useChatStore, useConversationStore } from "@/stores";
import type { ChatMessage, ChatPerson, TurnUsage } from "@/types";
import type { Agent } from "@/types/agents";

import type { PinnedPrompts } from "./chat-container";
import type { MessageAction } from "./message-action";
import { RoundedCost } from "./message-cost";
import { ReactionPicker, ReactionStrip } from "./reaction-strip";
import { useReportAction } from "./report-message";
import { replyExcerpt, replyPassage } from "./reply-quote";
import { useRoomThreads } from "./room-threads";
import { useSkillShortcut } from "./skill-shortcut";
import { TURN_ACTION } from "./turn-action";
import { useTurnShortcuts } from "./turn-shortcuts";

interface MessageActionsInput {
  message: ChatMessage;
  isUser: boolean;
  /** A teammate's words in a project's chat, which are not the reader's. */
  teammate: ChatPerson | null;
  agent?: Agent;
  /** What Copy takes: the answer and the drafts the turn wrote. */
  copyText: string;
  onRegenerate?: () => void;
  onFork?: (messageId: string) => void;
  forkingMessageId: string | null;
  pins?: PinnedPrompts;
  /** What the person asked for, on the answer that ends the turn. */
  request?: string;
  asked?: AskedBefore;
  /** Ask the reader whether the answer helped, under it. */
  onRate: () => void;
  /** The passage selected in this message, when Reply should quote that rather than the start. */
  selectedPassage?: () => string | null;
  /** The saved segment that passage belongs to, when a merged turn kept that id. */
  selectedPassageMessageId?: () => string | null;
}

/**
 * Everything a reader can do with one message, once for the desktop's menu and
 * the phone's sheet, with the dialogs those actions open and the reply.
 *
 * Reacting and replying are not in the list: they are the two things done most,
 * so both surfaces draw them on their own, a tap away.
 */
export function useMessageActions({
  message,
  isUser,
  teammate,
  agent,
  copyText,
  onRegenerate,
  onFork,
  forkingMessageId,
  pins,
  request,
  asked,
  onRate,
  selectedPassage,
  selectedPassageMessageId,
}: MessageActionsInput): {
  actions: MessageAction[];
  dialogs: ReactNode;
  copyInline: () => void;
  reply: (() => void) | null;
  quotePassage: ((passage: string) => void) | null;
} {
  const t = useTranslations("chat");
  const tCommon = useTranslations("common");
  const tRooms = useTranslations("rooms");
  const tDatasets = useTranslations("datasets");
  const setReplyTo = useChatStore((state) => state.setReplyTo);
  const { copy, copied } = useCopyToClipboard();
  const canAddToDataset = useCanAddToDataset();
  const [addingToDataset, setAddingToDataset] = useState(false);
  const saved = !message.isTemporaryId;
  const answer = !isUser && saved;

  const skill = useSkillShortcut(
    !isUser && request && !message.isStreaming && message.content
      ? { request, answer: message.content, conversationId: message.conversationId }
      : null,
  );
  const shortcuts = useTurnShortcuts(
    isUser && !pins && saved && message.content
      ? { request: message.content, agentId: agent?.id ?? null }
      : null,
  );
  const report = useReportAction(
    (!isUser || teammate) && saved && message.conversationId
      ? {
          conversationId: message.conversationId,
          messageId: message.id,
          author: teammate ? { id: teammate.user_id, name: teammate.name } : null,
        }
      : null,
  );

  // After a menu closes there is no button left to confirm the copy.
  const copyAnswer = async (inline: boolean) => {
    if (!(await copy(copyText))) toast.error(tCommon("copyFailed"));
    else if (!inline) toast.success(t("copy.copiedToClipboard"));
  };
  const actions: MessageAction[] = [];
  if (copyText) {
    actions.push({
      id: "copy",
      label: t(copied ? "copy.copied" : "copy.copy"),
      icon: copied ? Check : Copy,
      onSelect: () => void copyAnswer(false),
    });
  }
  const reader = useContext(ReaderContext);
  if (reader && !isUser && !message.isStreaming && message.content.trim()) {
    actions.push({
      id: "listen",
      label: t("answerMedia.read"),
      icon: Volume2,
      onSelect: () => reader.current?.read(message.content),
    });
  }
  if (!isUser && onRegenerate) {
    actions.push({
      id: "regenerate",
      label: t("regenerate"),
      icon: RefreshCw,
      onSelect: onRegenerate,
    });
  }
  if (skill) actions.push(skill);
  // A fork copies the stored history up to this answer, so it needs the saved
  // row; the server refuses one a run is still writing.
  if (message.role === "assistant" && onFork && saved) {
    actions.push({
      id: "fork",
      label: t(forkingMessageId === message.id ? "forking" : "fork"),
      icon: GitBranch,
      onSelect: () => onFork(message.id),
      disabled: forkingMessageId !== null,
    });
  }
  if (isUser && pins && message.content) {
    const pinned = pins.pinned.includes(message.content);
    const prompt = message.content;
    actions.push({
      id: "pin",
      label: pinned ? t("unpinQuestion") : t("pinQuestion"),
      icon: pinned ? PinOff : Pin,
      onSelect: () => pins.toggle(prompt),
    });
  }
  actions.push(...shortcuts.actions);
  // A rating is stored against the saved message; a turn that failed before the
  // server saved it has only a client id, which the endpoint refuses.
  if (answer) {
    actions.push({ id: "rate", label: t("actions.rate"), icon: ThumbsUp, onSelect: onRate });
  }
  if (answer && canAddToDataset) {
    actions.push({
      id: "dataset",
      label: tDatasets("addToDataset"),
      icon: DatabaseZap,
      onSelect: () => setAddingToDataset(true),
    });
  }
  if (report.action) actions.push({ ...report.action, destructive: true });

  // Stored messages only: a reply names the row it answers, and a message still
  // on this tab's own id has none yet. In a room a reply is written in the
  // message's thread rather than quoted (#3902); inside the thread its own
  // composer is the reply.
  const threads = useRoomThreads();
  const [confirmRemoval, setConfirmRemoval] = useState(false);
  const [removing, setRemoving] = useState(false);
  const chatApi = useChatStore.useApi();
  const conversationApi = useConversationStore.useApi();
  const roomId = threads?.roomId;
  async function remove(everyone: boolean) {
    if (!roomId || removing) return;
    setRemoving(true);
    try {
      const removed = await removeRoomMessage(roomId, message.id, everyone);
      removeFromRoom(chatApi.getState(), conversationApi.getState(), removed);
      threads?.forgetQuotes?.();
      setConfirmRemoval(false);
    } catch {
      toast.error(t("input.deleteFailed"));
    } finally {
      setRemoving(false);
    }
  }
  if (roomId && saved && !message.isStreaming) {
    actions.push({
      id: "hide",
      icon: EyeOff,
      label: t("input.deleteForMe"),
      disabled: removing,
      onSelect: () => void remove(false),
    });
    if (
      threads?.canModerate ||
      (isUser && threads?.myId && threads.myId === message.sender?.user_id)
    )
      actions.push({
        id: "delete",
        icon: Trash2,
        label: t("input.deleteForEveryone"),
        destructive: true,
        disabled: removing,
        onSelect: () => setConfirmRemoval(true),
      });
  }

  // Before what hides or deletes the message, which stay last.
  if (saved && !message.isStreaming) {
    const last = actions.findIndex((action) => action.id === "hide");
    const kept = threads?.keep?.({ id: message.id, content: message.content }) ?? [];
    const onReaders = threads?.onReaders;
    if (onReaders)
      kept.push({
        id: "room-readers",
        icon: CheckCheck,
        label: tRooms("readers.title"),
        onSelect: () => onReaders(message),
      });
    actions.splice(last < 0 ? actions.length : last, 0, ...kept);
  }

  const openThread = threads?.open;
  const replyable = saved && !message.isStreaming && (!!message.content || !!message.files?.length);
  let reply: (() => void) | null = null;
  let quotePassage: ((passage: string) => void) | null = null;
  if (replyable && openThread) reply = () => openThread(message.replyTo?.messageId ?? message.id);
  else if (replyable) {
    // In a chat the message is quoted over the composer; in a room's open thread,
    // over the thread's.
    const quote = threads === null ? setReplyTo : threads.answer;
    if (quote) {
      const answer = (passage: string | null) =>
        quote({
          messageId: (passage && selectedPassageMessageId?.()) || message.id,
          role: message.role,
          excerpt: passage ? replyPassage(passage) : replyExcerpt(message.content),
          passage: passage ? true : undefined,
          sender: isUser ? message.sender : undefined,
          account: isUser ? message.account : undefined,
          agentId: isUser ? undefined : (agent?.id ?? message.agentId),
          agentName: isUser ? undefined : agent?.name,
        });
      reply = () => answer(selectedPassage?.() ?? null);
      quotePassage = (passage) => answer(passage);
    }
  }

  return {
    actions,
    reply,
    quotePassage,
    copyInline: () => void copyAnswer(window.matchMedia?.(PHONE_QUERY).matches === true),
    dialogs: (
      <>
        {confirmRemoval && (
          <ConfirmDialog
            open
            destructive
            onOpenChange={setConfirmRemoval}
            title={t("input.deleteForEveryone")}
            description={t("input.confirmRemoval")}
            confirmLabel={t("input.deleteForEveryone")}
            loading={removing}
            onConfirm={() => remove(true)}
          />
        )}
        {shortcuts.dialog}
        {report.dialog}
        {addingToDataset && (
          <AddToDatasetDialog
            open
            onOpenChange={setAddingToDataset}
            messageId={message.id}
            answerAs="reference_answer"
            askAnswerAs
            ratedDown={message.user_rating === -1}
            asked={asked}
          />
        )}
      </>
    ),
  };
}

/** When a message was written and, for an answer, what it cost. */
export function MessageMeta({
  timestamp,
  usage,
  className,
}: {
  timestamp?: Date;
  usage?: TurnUsage;
  className?: string;
}) {
  if (!timestamp && !usage) return null;
  return (
    <span
      className={cn(
        "text-muted-foreground flex items-center gap-1.5 text-xs tabular-nums",
        className,
      )}
    >
      {timestamp &&
        new Date(timestamp).toLocaleString([], {
          weekday: "short",
          hour: "2-digit",
          minute: "2-digit",
        })}
      {usage && (
        <>
          {/* Gone with the figure when the cost has nothing to say. */}
          <span aria-hidden className="last:hidden">
            ·
          </span>
          <RoundedCost usage={usage} />
        </>
      )}
    </span>
  );
}

interface MessageToolbarProps {
  actions: MessageAction[];
  reply: (() => void) | null;
  react: ((emoji: string) => void) | null;
  mine: ReadonlySet<string>;
  meta: ReactNode;
  /** The gap the message's row puts between its parts, which the row's anchor takes back. */
  compact?: boolean;
  /** A room follow-up has no author line to hold the toolbar. */
  floating?: boolean;
  /** A message on the transcript's right, whose row hangs from the other side. */
  own?: boolean;
  /**
   * In the author's line itself, beside the name: where a message on the right
   * has one, so the row stands next to who wrote it rather than across the page.
   */
  inline?: boolean;
  /**
   * Under a long answer, where its reader finishes: Copy first, then the same
   * reactions, Reply and "⋯", and the time and cost beside them rather than in
   * the menu - the row at the top has scrolled out of view by then.
   */
  end?: boolean;
  copyInline?: () => void;
}

/**
 * A desktop's row on a message while the pointer rests on it: a face that opens
 * the six reactions, Reply, and "⋯" for the rest with the time and the cost
 * under them.
 *
 * As Grok has it: three quiet icons on the author's line, at the far end from
 * the name, so the emoji show only when asked for. The first child of the
 * message's row, at no height: an unseen row costs the transcript no space.
 * On a message on the right it sits in the author's line, left of the name.
 */
export function MessageToolbar({
  actions,
  reply,
  react,
  mine,
  meta,
  compact = false,
  floating = false,
  own = false,
  inline = false,
  end = false,
  copyInline,
}: MessageToolbarProps) {
  const t = useTranslations("chat");
  const [menuOpen, setMenuOpen] = useState(false);
  const [picking, setPicking] = useState(false);
  if (!react && !reply && actions.length === 0) return null;
  // The reader's own message hangs its row from the transcript's left edge,
  // where what it opens would run leftwards over the chat list.
  const align = (own && !inline) || end ? "start" : "end";
  const copy = end ? actions.find((action) => action.id === "copy") : undefined;
  const listen = end ? actions.find((action) => action.id === "listen") : undefined;
  const menu = actions.filter((action) => action !== copy && action !== listen);
  const row = (
    <div
      data-message-toolbar
      className={cn(
        "text-muted-foreground flex items-center gap-0.5",
        end
          ? "touch:hidden -ms-1.5"
          : inline
            ? "touch:hidden -my-1 me-1"
            : floating
              ? "bg-popover absolute -top-3.5 right-3 z-10 rounded-full border px-0.5 shadow-sm"
              : cn("absolute top-0", own ? "left-0" : "right-0"),
        // Unseen rather than `hidden` until the pointer rests on the message, so Tab
        // still reaches its buttons and focusing one shows the row.
        menuOpen || picking
          ? "pointer-events-auto"
          : "opacity-0 group-hover:pointer-events-auto group-hover:opacity-100 has-[:focus-visible]:pointer-events-auto has-[:focus-visible]:opacity-100",
      )}
    >
      {copy && (
        <button
          type="button"
          onClick={copyInline ?? copy.onSelect}
          aria-live="polite"
          title={copy.label}
          aria-label={copy.label}
          className={cn(TURN_ACTION, "rounded-full")}
        >
          <copy.icon className={copy.icon === Check ? "max-md:text-success" : undefined} />
        </button>
      )}
      {listen && (
        <button
          type="button"
          onClick={listen.onSelect}
          aria-label={listen.label}
          className={cn(TURN_ACTION, "rounded-full")}
        >
          <listen.icon />
        </button>
      )}
      {react && (
        <ReactionPicker
          onPick={react}
          mine={mine}
          onOpenChange={setPicking}
          align={align}
          className={cn(TURN_ACTION, "rounded-full")}
        />
      )}
      {reply && (
        <button
          type="button"
          onPointerDown={(event) => {
            if (window.getSelection()?.isCollapsed === false) event.preventDefault();
          }}
          onClick={reply}
          title={t("reply.reply")}
          aria-label={t("reply.reply")}
          className={cn(TURN_ACTION, "rounded-full")}
        >
          <CornerUpLeft />
        </button>
      )}
      {menu.length > 0 && (
        <DropdownMenu open={menuOpen} onOpenChange={setMenuOpen}>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              title={t("actions.more")}
              aria-label={t("actions.more")}
              className={cn(TURN_ACTION, "rounded-full")}
            >
              <MoreHorizontal />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align={align} className="min-w-52">
            {menu.map((action) => (
              <DropdownMenuItem
                key={action.id}
                onSelect={action.onSelect}
                disabled={action.disabled}
                className={cn(action.destructive && "text-destructive focus:text-destructive")}
              >
                <action.icon aria-hidden />
                {action.label}
              </DropdownMenuItem>
            ))}
            {meta && !end && (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuLabel className="font-normal">{meta}</DropdownMenuLabel>
              </>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      {end && meta && <span className="ms-2 hidden md:inline-flex">{meta}</span>}
    </div>
  );
  if (inline || end) return row;
  return (
    <div
      className={cn(
        "touch:hidden pointer-events-none relative z-20 h-0 self-stretch",
        floating ? "-mb-0.5" : compact ? "-mb-1.5" : "-mb-2",
      )}
    >
      {row}
    </div>
  );
}

interface MessageSheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The message itself, cut short, lifted above the blurred chat. */
  preview: ReactNode;
  actions: MessageAction[];
  reply: (() => void) | null;
  react: ((emoji: string) => void) | null;
  mine: ReadonlySet<string>;
  meta: ReactNode;
  end: boolean;
}

/**
 * Reactions and actions slide up together below a compact preview.
 * Anything chosen closes it first, so a dialog an action opens is not under it.
 */
export function MessageSheet({
  open,
  onOpenChange,
  preview,
  actions,
  reply,
  react,
  mine,
  meta,
  end,
}: MessageSheetProps) {
  const t = useTranslations("chat");
  const run = (then: () => void) => () => {
    onOpenChange(false);
    then();
  };
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 fixed inset-0 z-50 bg-black/40" />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          onClick={(event) => {
            if (event.target === event.currentTarget) onOpenChange(false);
          }}
          className="chat-action-tray fixed inset-x-0 bottom-0 z-50 mx-auto flex max-w-lg flex-col gap-3"
        >
          <DialogPrimitive.Title className="sr-only">{t("actions.title")}</DialogPrimitive.Title>
          <div
            className={cn(
              "mx-4 max-h-[22dvh] max-w-full overflow-hidden rounded-2xl shadow-md",
              end ? "self-end" : "self-start",
            )}
          >
            {preview}
          </div>
          {react && (
            <div
              data-reactions
              className="bg-popover mx-3 flex shrink-0 justify-center overflow-x-auto rounded-full border p-1 shadow-lg"
            >
              <ReactionStrip onPick={(emoji) => run(() => react(emoji))()} mine={mine} large />
            </div>
          )}
          <div className="bg-card max-h-[50dvh] min-h-0 overflow-y-auto overscroll-contain rounded-t-[28px] px-2 pb-[calc(0.75rem+var(--safe-bottom,0px))] shadow-xl">
            <div
              aria-hidden
              className="bg-muted-foreground/40 mx-auto my-2.5 h-1 w-9 rounded-full"
            />
            <ActionSheetGroup>
              {reply && (
                <ActionSheetButton
                  icon={CornerUpLeft}
                  label={t("reply.reply")}
                  onClick={run(reply)}
                />
              )}
              {actions.map((action) => (
                <ActionSheetButton
                  key={action.id}
                  icon={action.icon}
                  label={action.label}
                  onClick={run(action.onSelect)}
                  disabled={action.disabled}
                />
              ))}
            </ActionSheetGroup>
            {meta && <div className="flex justify-center pt-2">{meta}</div>}
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
