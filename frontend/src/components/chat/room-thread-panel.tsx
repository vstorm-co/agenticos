"use client";

import type { ReactNode } from "react";
import { MessagesSquare } from "lucide-react";
import { useTranslations } from "next-intl";

import type { ChatMessage } from "@/types";

import { ChatPanelHeader, ChatSidePanel } from "./chat-side-panel";
import { MessageList } from "./message-list";
import { RoomThreadsContext, type RoomThreads } from "./room-threads";

// Inside the thread nothing opens another one, and no reply heads one.
const IN_THREAD: RoomThreads = { replies: () => [] };

/**
 * A room's thread docked beside it (#3902): its first message, the replies under
 * it, and a composer writing into it. The room stays open and writable beside it;
 * on a narrow screen the thread takes the whole of it. `composer` is the room's
 * own, given the thread.
 */
export function RoomThreadPanel({
  root,
  replies,
  contained,
  onClose,
  composer,
}: {
  root: ChatMessage;
  replies: ChatMessage[];
  contained: boolean;
  onClose: () => void;
  composer: ReactNode;
}) {
  const t = useTranslations("chat.thread");
  return (
    <ChatSidePanel label={t("title")} contained={contained} onClose={onClose} sizing="sources">
      {/* The sidebar's shade, not the card's: the room stays the brightest, the
          thread reads as the column beside it. */}
      <div className="bg-sidebar flex min-h-0 flex-1 flex-col">
        <ChatPanelHeader
          title={t("title")}
          icon={<MessagesSquare className="size-4" />}
          closeLabel={t("close")}
          onClose={onClose}
        />
        <div className="min-h-0 flex-1 scrollbar-thin overflow-y-auto overscroll-contain px-4 py-3">
          <RoomThreadsContext value={IN_THREAD}>
            <MessageList messages={[root]} />
            <div className="text-muted-foreground flex items-center gap-3 pb-3 text-xs">
              {t("replies", { count: replies.length })}
              <span className="bg-border h-px flex-1" aria-hidden />
            </div>
            <MessageList messages={replies} />
          </RoomThreadsContext>
        </div>
        {/* The room's own box: a thread is written in the same way the room is. */}
        <div className="shrink-0 p-3">
          <div className="panel composer-box focus-within:border-foreground/20 rounded-2xl px-2.5 pt-1 pb-0.5 transition-colors">
            {composer}
          </div>
        </div>
      </div>
    </ChatSidePanel>
  );
}
