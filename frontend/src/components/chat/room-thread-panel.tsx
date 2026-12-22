"use client";

import { useCallback, useMemo, useRef, type ComponentProps } from "react";
import { MessagesSquare } from "lucide-react";
import { useTranslations } from "next-intl";

import { useFollowContent } from "@/hooks/use-follow-content";
import { useReaderScrolledUp } from "@/hooks/use-reader-scrolled-up";
import type { ChatMessage, ChatPerson } from "@/types";
import { TypingIndicator } from "./typing-indicator";

import { ChatInput } from "./chat-input";
import { ChatPanelHeader, ChatSidePanel } from "./chat-side-panel";
import { useChatWorkspace } from "./chat-workspace-context";
import { MessageList } from "./message-list";
import { RoomThreadsContext, type RoomThreads } from "./room-threads";

/**
 * A room's thread docked beside it (#3902): its first message, the replies under
 * it, and a composer writing into it. The room stays open and writable beside it;
 * on a narrow screen the thread takes the whole of it. `composer` is the room's
 * own, given the thread.
 */
export function RoomThreadPanel({
  root,
  replies,
  typing = [],
  roomAccess,
  contained,
  onClose,
  composer,
  present,
  approval,
}: {
  root: ChatMessage;
  replies: ChatMessage[];
  typing?: ChatPerson[];
  roomAccess?: Pick<RoomThreads, "myId" | "roomId" | "canModerate" | "people" | "onReaders">;
  contained: boolean;
  onClose: () => void;
  composer: ComponentProps<typeof ChatInput>;
  /** Who has the room open now, by user id. */
  present: ReadonlySet<string>;
  /** What an agent's run asked in the thread waits on, as the room draws it. */
  approval?: RoomThreads["approval"];
}) {
  const t = useTranslations("chat.thread");
  const workspace = useChatWorkspace();
  // Escape returns to the thread before dismissing it. Keep the editor mounted.
  const dismiss = workspace?.activePanel ? workspace.close : onClose;
  const dropArea = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const scrolledUp = useRef(false);
  const readingHistory = useCallback(() => scrolledUp.current, []);
  useReaderScrolledUp(scroller, scrolledUp);
  useFollowContent(scroller, content, readingHistory);

  function sendReply(...args: Parameters<typeof composer.onSend>) {
    composer.onSend(...args);
    scrolledUp.current = false;
    const element = scroller.current;
    if (element) element.scrollTop = element.scrollHeight;
  }

  // Inside the thread nothing opens another one, and no reply heads one.
  const inThread = useMemo<RoomThreads>(
    () => ({
      roomId: roomAccess?.roomId,
      myId: roomAccess?.myId,
      people: roomAccess?.people,
      onReaders: roomAccess?.onReaders,
      canModerate: roomAccess?.canModerate,
      replies: () => [],
      present,
      approval,
    }),
    [present, approval, roomAccess],
  );
  // The message heads the thread here, alone: how its run ended is drawn in the
  // room, under the answer, and alone here it would read as never answered.
  const heading = useMemo(() => [{ ...root, runFailed: undefined }], [root]);
  return (
    <ChatSidePanel label={t("title")} contained={contained} onClose={dismiss} sizing="sources">
      {/* The conversation list's shade, not the card's: the room stays the brightest, the
          thread reads as the column beside it. */}
      <div ref={dropArea} className="bg-sidebar-secondary relative flex min-h-0 flex-1 flex-col">
        <ChatPanelHeader
          title={t("title")}
          icon={<MessagesSquare className="size-4" />}
          closeLabel={t("close")}
          onClose={onClose}
        />
        <div
          ref={scroller}
          data-thread-scroller
          className="min-h-0 flex-1 scrollbar-thin overflow-y-auto overscroll-contain px-4 py-3"
        >
          <div ref={content}>
            <RoomThreadsContext value={inThread}>
              <MessageList messages={heading} />
              <div className="text-muted-foreground flex items-center gap-3 py-1 text-xs font-medium">
                {t("replies", { count: replies.length })}
                <span className="bg-border h-px flex-1" aria-hidden />
              </div>
              <MessageList messages={replies} previousTimestamp={root.timestamp} />
            </RoomThreadsContext>
          </div>
        </div>
        {/* The room's own box: a thread is written in the same way the room is. */}
        <div className="shrink-0 p-3">
          <TypingIndicator people={typing} />
          <div className="panel composer-box focus-within:border-foreground/20 rounded-2xl px-2.5 pt-1 pb-0.5 transition-colors">
            <ChatInput {...composer} dropArea={dropArea} onSend={sendReply} />
          </div>
        </div>
      </div>
    </ChatSidePanel>
  );
}
