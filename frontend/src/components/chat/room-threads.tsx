"use client";

import { createContext, useContext, type ReactNode } from "react";
import { Bot, ChevronRight, UserRound } from "lucide-react";
import { useTranslations } from "next-intl";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import { useAuthStore } from "@/stores";
import type { ChatMessage, ChatPerson, MessageReply, RoomThread } from "@/types";
import type { RoomReader } from "@/types/room-activity";
import type { Agent } from "@/types/agents";

import type { MessageAction } from "./message-action";
import { PersonFace } from "./person-face";
import { replyExcerpt } from "./reply-quote";
import { YouFace } from "./you-face";

/**
 * A room's threads, for the messages drawn in it (#3902). Present only in a room:
 * there a reply opens a thread rather than quoting the message above the composer,
 * and a message heading a thread says how many replies wait under it.
 */
export interface RoomThreads {
  roomId?: string;
  myId?: string;
  canModerate?: boolean;
  /** A message was taken back: read again whatever else quotes the room. */
  forgetQuotes?: () => unknown;
  /** Open the thread `rootId` heads. Absent inside a thread, which is already open. */
  open?: (rootId: string) => void;
  /** Inside a thread: answer one of its replies, quoting it. */
  answer?: (reply: MessageReply) => void;
  /** The replies of the thread under a message, oldest first. */
  replies: (messageId: string) => ChatMessage[];
  /** What the room can keep of a message: a pin, a decision, a task. */
  keep?: (message: { id: string; content: string }) => MessageAction[];
  /** The room's people by user id, so a name in a message wears its owner's face. */
  people?: ReadonlyMap<string, ChatPerson>;
  /** The first message the reader comes to as new; the line stands over it. */
  firstUnread?: string | null;
  /** How far the other members have read, drawn as faces; absent in a thread. */
  readers?: readonly RoomReader[];
  /** Say who has read a message. */
  onReaders?: (message: ChatMessage) => void;
  /** Who has the room open now, by user id: their faces carry a dot. */
  present?: ReadonlySet<string>;
  /**
   * What an agent's run waits on, or how it was answered, drawn under the last of
   * that run's messages: in a room a decision is read where the agent asked for it.
   */
  approval?: (runId: string) => ReactNode;
  /** Whether a run waits for a decision, said beside the thread it is asked in. */
  waiting?: (runId: string) => boolean;
}

export const RoomThreadsContext = createContext<RoomThreads | null>(null);

/** The room's threads, or `null` outside a room. */
export function useRoomThreads(): RoomThreads | null {
  return useContext(RoomThreadsContext);
}

/**
 * The thread a reply under `root` is written in, and who answers it unnamed:
 * the agent whose thread it is. In a thread a person started that is nobody, even
 * where the message quoted is an agent's: there an agent is asked by its name.
 */
export function roomThread(root: ChatMessage, quoted?: MessageReply): RoomThread {
  const agentId = root.role === "assistant" ? root.agentId : undefined;
  // A question to an agent is answered under it, so what follows there is for that agent.
  const asked = root.mentions?.find((mention) => mention.kind === "participant")?.id;
  return {
    root: {
      messageId: root.id,
      role: root.role,
      excerpt: replyExcerpt(root.content),
      sender: root.role === "user" ? root.sender : undefined,
      agentId,
      quoted,
    },
    agentId: agentId ?? asked,
  };
}

/** Who wrote each reply, once each in the order they first answered: at most three. */
function repliers(replies: ChatMessage[], me: string | undefined): ChatMessage[] {
  const seen = new Map<string, ChatMessage>();
  for (const reply of replies) {
    const who =
      reply.role === "assistant"
        ? `agent:${reply.agentId}`
        : reply.senderGone
          ? "former"
          : reply.sender && reply.sender.user_id !== me
            ? `person:${reply.sender.user_id}`
            : "you";
    if (!seen.has(who)) seen.set(who, reply);
  }
  return [...seen.values()].slice(0, 3);
}

function ReplierFace({ reply, agent }: { reply: ChatMessage; agent: Agent | undefined }) {
  if (reply.role === "assistant")
    return agent ? (
      <AgentAvatar
        agentId={agent.id}
        slug={agent.slug}
        hasAvatar={agent.has_avatar}
        colorSlot={agent.avatar_color}
        size="sm"
        className="h-full w-full border-0"
      />
    ) : (
      <Bot className="text-muted-foreground size-3" />
    );
  if (reply.senderGone) return <UserRound className="text-muted-foreground size-3" aria-hidden />;
  return reply.sender ? (
    <PersonFace person={reply.sender} className="h-full w-full text-[9px]" />
  ) : (
    <YouFace />
  );
}

/** "2 replies, last at 09:20" under a message heading a thread, with who wrote them. */
export function ThreadLink({
  message,
  agents,
}: {
  message: ChatMessage;
  agents: Map<string, Agent>;
}) {
  const threads = useRoomThreads();
  const t = useTranslations("chat.thread");
  const me = useAuthStore((state) => state.user?.id);
  const replies = threads?.replies(message.id) ?? [];
  const open = threads?.open;
  const last = replies.at(-1)?.timestamp;
  const waiting = replies.some((reply) => reply.runId && threads?.waiting?.(reply.runId));
  if (open === undefined || last === undefined) return null;
  return (
    // Under the message's words, beside its author's face, as a room sets it.
    <div className="flex flex-wrap items-center gap-x-1.5 pb-2 pl-11 text-xs">
      <button
        type="button"
        onClick={() => open(message.id)}
        className="text-foreground hover:bg-control focus-visible:ring-ring touch:min-h-11 -ms-1.5 inline-flex min-h-8 max-w-full items-center gap-1.5 rounded-full px-1.5 font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none"
      >
        <span className="flex -space-x-1" aria-hidden>
          {repliers(replies, me).map((reply) => (
            <span
              key={reply.id}
              data-thread-face
              className="ring-background flex size-5 items-center justify-center overflow-hidden rounded-full ring-2"
            >
              <ReplierFace
                reply={reply}
                agent={reply.agentId ? agents.get(reply.agentId) : undefined}
              />
            </span>
          ))}
        </span>
        {t("replies", { count: replies.length })}
        <ChevronRight className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
      </button>
      {waiting ? (
        <span className="text-warning-ink">{t("waiting")}</span>
      ) : (
        <span className="text-muted-foreground tabular-nums">
          {t("lastReply", {
            time: last.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
          })}
        </span>
      )}
    </div>
  );
}
