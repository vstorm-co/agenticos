"use client";

import {
  type ComponentProps,
  useCallback,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Maximize2, MessagesSquare, Minimize2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { useFollowContent } from "@/hooks/use-follow-content";
import { useRoomActivity } from "@/hooks/use-room-activity";
import { useReaderScrolledUp } from "@/hooks/use-reader-scrolled-up";
import { cn } from "@/lib/utils";
import { useChatReadingStore } from "@/stores/chat-reading-store";
import { useRoomLayoutStore } from "@/stores/room-layout-store";
import type { ChatMessage, ChatPerson, MessageReply } from "@/types";
import { TypingIndicator } from "./typing-indicator";

import { ChatInput } from "./chat-input";
import { ChatPanelHeader, ChatSidePanel } from "./chat-side-panel";
import { useChatWorkspace, type WorkspacePanel } from "./chat-workspace-context";
import { MessageList } from "./message-list";
import { RoomThreadsContext, type RoomThreads } from "./room-threads";

/** Lines stay readable across a whole window: one centred column. */
const FULL_SCREEN_COLUMN = "mx-auto w-full max-w-4xl";

/**
 * A room's thread docked beside it (#3902): its first message, the replies under
 * it, and a composer writing into it. The room stays open and writable
 * beside it; on a narrow screen, or when the reader asks, the thread takes the
 * whole of it. `composer` is the room's own, given the thread.
 */
export function RoomThreadPanel({
  root,
  replies,
  typing = [],
  roomAccess,
  contained,
  onClose,
  onAnswer,
  composer,
  present,
  approval,
}: {
  root: ChatMessage;
  replies: ChatMessage[];
  typing?: ChatPerson[];
  roomAccess?: Pick<
    RoomThreads,
    "myId" | "roomId" | "canModerate" | "people" | "onReaders" | "keep" | "forgetQuotes"
  >;
  contained: boolean;
  onClose: () => void;
  /** Answer one of the replies, which the composer then quotes. */
  onAnswer: (reply: MessageReply) => void;
  composer: ComponentProps<typeof ChatInput>;
  /** Who has the room open now, by user id. */
  present: ReadonlySet<string>;
  /** What an agent's run asked in the thread waits on, as the room draws it. */
  approval?: RoomThreads["approval"];
}) {
  const t = useTranslations("chat.thread");
  const workspace = useChatWorkspace();
  // Escape returns to the thread before dismissing it. Keep the editor mounted.
  const [fullScreen, setFullScreen] = useState(false);
  const leaveFullScreen = useCallback(() => setFullScreen(false), []);
  const dismiss = workspace?.activePanel ? workspace.close : fullScreen ? leaveFullScreen : onClose;
  const threadWidth = useRoomLayoutStore((state) => state.threadWidth);
  const setThreadWidth = useRoomLayoutStore((state) => state.setThreadWidth);
  const FullScreenIcon = fullScreen ? Minimize2 : Maximize2;
  const dropArea = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const scrolledUp = useRef(false);
  const readingHistory = useCallback(() => scrolledUp.current, []);
  useReaderScrolledUp(scroller, scrolledUp);
  // An agent's answer written while the thread is open. A thread opened later
  // starts at its end, as any conversation does.
  const written = useRef(false);
  const last = replies.at(-1);
  const writing = last?.isStreaming === true;
  const theirs = last?.role === "user";
  useLayoutEffect(() => {
    if (writing) written.current = true;
    else if (theirs) written.current = false;
  }, [writing, theirs]);
  const answerStart = useCallback(
    () =>
      written.current && !useChatReadingStore.getState().followAnswers
        ? ([...(content.current?.querySelectorAll<HTMLElement>("[data-message-id]") ?? [])].at(
            -1,
          ) ?? null)
        : null,
    [],
  );
  useFollowContent(scroller, content, readingHistory, answerStart);

  function sendReply(...args: Parameters<typeof composer.onSend>) {
    composer.onSend(...args);
    scrolledUp.current = false;
    const element = scroller.current;
    if (element) element.scrollTop = element.scrollHeight;
  }

  // Inside the thread nothing opens another one: a reply to a reply quotes it here.
  const inThread = useMemo<RoomThreads>(
    () => ({
      roomId: roomAccess?.roomId,
      myId: roomAccess?.myId,
      people: roomAccess?.people,
      onReaders: roomAccess?.onReaders,
      canModerate: roomAccess?.canModerate,
      keep: roomAccess?.keep,
      forgetQuotes: roomAccess?.forgetQuotes,
      replies: () => [],
      answer: onAnswer,
      present,
      approval,
    }),
    [present, approval, roomAccess, onAnswer],
  );
  // The message heads the thread here, alone: how its run ended is drawn in the
  // room, under the answer, and alone here it would read as never answered.
  const heading = useMemo(() => [{ ...root, runFailed: undefined }], [root]);
  return (
    <ChatSidePanel
      label={t("title")}
      contained={contained}
      onClose={dismiss}
      sizing="thread"
      savedWidth={threadWidth}
      onWidthChange={setThreadWidth}
      fullScreen={fullScreen}
    >
      {/* The conversation list's shade, not the card's: the room stays the brightest, the
          thread reads as the column beside it. */}
      <div ref={dropArea} className="bg-sidebar-secondary relative flex min-h-0 flex-1 flex-col">
        <ChatPanelHeader
          title={t("title")}
          icon={<MessagesSquare className="size-4" />}
          closeLabel={t("close")}
          onClose={onClose}
          actions={
            !contained && (
              <button
                type="button"
                onClick={() => setFullScreen(!fullScreen)}
                aria-label={t(fullScreen ? "exitFullScreen" : "fullScreen")}
                title={t(fullScreen ? "exitFullScreen" : "fullScreen")}
                className={cn(
                  "text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-ring size-8 shrink-0 items-center justify-center rounded-lg outline-none focus-visible:ring-2",
                  // A narrow chat already gives the thread the whole screen.
                  fullScreen ? "flex" : "hidden @min-[680px]/sources-layout:flex",
                )}
              >
                <FullScreenIcon className="size-4" aria-hidden />
              </button>
            )
          }
        />
        {roomAccess?.roomId && workspace?.room && (
          <ThreadTabs roomId={roomAccess.roomId} open={workspace.openPanel} />
        )}
        <div
          ref={scroller}
          data-thread-scroller
          className="min-h-0 flex-1 scrollbar-thin overflow-y-auto overscroll-contain px-4 py-3"
        >
          <div ref={content} className={cn(fullScreen && FULL_SCREEN_COLUMN)}>
            <RoomThreadsContext value={inThread}>
              <MessageList messages={heading} />
              <div className="text-muted-foreground flex items-center gap-3 py-1 text-xs font-medium">
                {t("replies", { count: replies.length })}
                <span className="bg-border h-px flex-1" aria-hidden />
              </div>
              <MessageList
                messages={replies}
                previousTimestamp={root.timestamp}
                question={root.role === "user" && root.content ? root.content : undefined}
              />
            </RoomThreadsContext>
          </div>
        </div>
        {/* The room's own box: a thread is written in the same way the room is. */}
        <div className={cn("shrink-0 p-3", fullScreen && FULL_SCREEN_COLUMN)}>
          <TypingIndicator people={typing} />
          <div className="panel composer-box focus-within:border-foreground/20 rounded-2xl px-3 pt-1 pb-0.5 transition-colors">
            <ChatInput {...composer} dropArea={dropArea} onSend={sendReply} />
          </div>
        </div>
      </div>
    </ChatSidePanel>
  );
}

/** The thread and what else the room keeps, one row: each opens where the thread stands. */
function ThreadTabs({
  roomId,
  open,
}: {
  roomId: string;
  open: (panel: WorkspacePanel, from?: HTMLElement | null) => void;
}) {
  const t = useTranslations("chat");
  const keeps = useTranslations("rooms.keeps.tab");
  const { tasks } = useRoomActivity(roomId);
  const others = [
    { panel: "tasks", label: keeps("tasks"), count: tasks.length },
    { panel: "files", label: t("workspace.files"), count: 0 },
  ] as const;
  return (
    <div className="flex shrink-0 items-center gap-1 px-3 pb-2 text-sm">
      <span className="bg-foreground/8 rounded-lg px-2.5 py-1 font-medium">
        {t("thread.title")}
      </span>
      {others.map(({ panel, label, count }) => (
        <button
          key={panel}
          type="button"
          onClick={(event) => open(panel, event.currentTarget)}
          className="text-muted-foreground hover:text-foreground focus-visible:ring-ring rounded-lg px-2.5 py-1 outline-none focus-visible:ring-2"
        >
          {label}
          {count > 0 && <span className="ms-1.5 text-xs tabular-nums">{count}</span>}
        </button>
      ))}
    </div>
  );
}
