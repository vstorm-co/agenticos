"use client";

import { useLayoutEffect, useRef, useState, type ComponentProps } from "react";
import { ArrowDown, ArrowUp, Play, RotateCcw, Send, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import type { QueuedMessage, SteerDraft } from "@/hooks/use-chat";
import { departMessage, glideRows, joinMessage } from "@/lib/send-motion";
import { cn } from "@/lib/utils";

interface PendingMessagesProps {
  /** Waiting for the agent's answer, in the order they will be sent. */
  messages: QueuedMessage[];
  /** Sent into the running task, until the model has read them. */
  steers?: SteerDraft[];
  onCancel: (id: string) => void;
  /** Sends a message the server refused again. */
  onRetry?: (id: string) => void;
  /** No connection: the queue goes when there is one, not after an answer. */
  waitingForNetwork?: boolean;
  /** Absent where nothing can be sent now - no running task to join. */
  onSendNow?: (id: string) => void;
  /** Absent where the order cannot change. */
  onMove?: (id: string, to: number) => void;
  onResume?: () => void;
  className?: string;
}

const ACTION =
  "text-muted-foreground hover:text-foreground hover:bg-foreground/[0.06] focus-visible:ring-ring touch:h-10 touch:min-w-10 inline-flex h-8 min-w-8 shrink-0 items-center justify-center gap-1.5 rounded-lg px-1.5 text-xs whitespace-nowrap transition-colors outline-none focus-visible:ring-2 disabled:pointer-events-none disabled:opacity-30 [&_svg]:size-4";

const BUBBLE =
  "text-foreground/80 max-w-full min-w-0 rounded-[20px] border-[1.5px] border-dashed px-4 py-2 text-start";

/** A waiting message. It moves on from where it stands: into the task, or the conversation. */
function WaitingBubble({ text, className, ...bubble }: ComponentProps<"div"> & { text: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const node = ref.current!;
    joinMessage(text, node);
    return () => departMessage(text, node);
  }, [text]);
  return <div ref={ref} className={cn(BUBBLE, className)} {...bubble} />;
}

/**
 * What the person typed while the agent worked, in the conversation where it will
 * land: their own bubbles, under the running answer, dashed until they are sent.
 *
 * A message waits for the answer, as in any chat. Each can be sent now instead,
 * into the running task, dropped, or moved: dragged, or stepped with the arrows,
 * because the queue is the order they go in. One sent into the task stays here,
 * marked, until the model has read it - then it is in the conversation, as the
 * person's own message, where it landed.
 */
export function PendingMessages({
  messages,
  steers = [],
  onCancel,
  onRetry,
  waitingForNetwork = false,
  onSendNow,
  onMove,
  onResume,
  className,
}: PendingMessagesProps) {
  const t = useTranslations("chat");
  const [dragging, setDragging] = useState<string | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const list = useRef<HTMLDivElement>(null);
  const places = useRef<ReadonlyMap<string, number>>(new Map());
  useLayoutEffect(() => {
    places.current = list.current ? glideRows(list.current, places.current) : new Map();
  }, [messages, steers]);
  if (messages.length === 0 && steers.length === 0) return null;
  const paused = messages.some((message) => message.paused);

  const endDrag = () => {
    setDragging(null);
    setOver(null);
  };

  return (
    <div ref={list} className={cn("relative flex flex-col items-end gap-2 text-base", className)}>
      {steers.map((steer) => (
        <WaitingBubble
          key={steer.id}
          data-glide={steer.id}
          text={steer.text}
          className="border-foreground/20 max-w-[85%]"
        >
          <p className="line-clamp-3 wrap-anywhere whitespace-pre-wrap">{steer.text}</p>
          <p className="text-muted-foreground mt-0.5 flex items-center gap-1.5 text-xs">
            <Spinner className="size-3 shrink-0" aria-hidden />
            {t("sentIntoTask")}
          </p>
        </WaitingBubble>
      ))}

      {messages.length > 0 && (
        <ol
          aria-label={t("queuedCount", { count: messages.length })}
          className="flex w-full flex-col items-end gap-2"
        >
          {messages.map((message, index) => {
            const fileCount = message.files?.length ?? 0;
            const held = message.refused !== undefined || message.roomUnconfirmed;
            const pointsAt = message.mentions?.length ?? 0;
            const quoted = message.replyTo !== undefined;
            return (
              <li
                key={message.id}
                data-glide={message.id}
                draggable={onMove !== undefined}
                onDragStart={(event) => {
                  event.dataTransfer.effectAllowed = "move";
                  setDragging(message.id);
                }}
                onDragOver={(event) => {
                  if (dragging === null) return;
                  event.preventDefault();
                  setOver(index);
                }}
                onDrop={(event) => {
                  event.preventDefault();
                  if (dragging !== null) onMove?.(dragging, index);
                  endDrag();
                }}
                onDragEnd={endDrag}
                className={cn(
                  // The actions stand beside the bubble; on a phone, under it.
                  "group step-card-in flex max-w-[92%] flex-row-reverse items-center gap-1 max-md:flex-col max-md:items-end",
                  dragging === message.id && "opacity-40",
                )}
              >
                <WaitingBubble
                  text={message.content}
                  className={cn(
                    onMove && "cursor-grab",
                    held
                      ? "border-destructive-ink/50"
                      : index === 0
                        ? "border-foreground/40"
                        : "border-foreground/20",
                    over === index && dragging !== message.id && "bg-foreground/[0.06]",
                  )}
                >
                  <p
                    title={message.content}
                    className="line-clamp-3 wrap-anywhere whitespace-pre-wrap"
                  >
                    {message.content}
                  </p>
                  {fileCount > 0 && (
                    <p className="text-muted-foreground text-xs">
                      {t("fileCount", { count: fileCount })}
                    </p>
                  )}
                  {held && (
                    <p className="text-destructive-ink text-xs">
                      {message.refused !== undefined
                        ? t("queuedNotSent", { reason: message.refused })
                        : t("roomUnconfirmed")}
                    </p>
                  )}
                </WaitingBubble>
                {/* On hover, as the actions under a message are; always there on
                    a touch screen. The arrows are the keyboard's way to reorder. */}
                <div
                  className={cn(
                    "touch:opacity-100 flex shrink-0 items-center opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100",
                    // A refused message waits on the person: its choices stay out.
                    held && "opacity-100",
                  )}
                >
                  {held && onRetry && (
                    <button type="button" onClick={() => onRetry(message.id)} className={ACTION}>
                      <RotateCcw aria-hidden />
                      {t("queuedRetry")}
                    </button>
                  )}
                  {onSendNow && !message.roomUnconfirmed && !paused && !message.retryOf && (
                    <button
                      type="button"
                      onClick={() => onSendNow(message.id)}
                      // Neither a file nor a mention can ride along into a running task,
                      // and a thread's reply is for that thread's agent.
                      disabled={
                        fileCount > 0 || pointsAt > 0 || quoted || message.thread !== undefined
                      }
                      title={
                        fileCount > 0
                          ? t("sendNowNotWithFiles")
                          : pointsAt > 0
                            ? t("sendNowNotWithMentions")
                            : quoted
                              ? t("sendNowNotWithQuote")
                              : message.thread !== undefined
                                ? t("sendNowNotInThread")
                                : t("sendNowHint")
                      }
                      className={ACTION}
                    >
                      <Send aria-hidden />
                      {t("sendNow")}
                    </button>
                  )}
                  {onMove && messages.length > 1 && (
                    <>
                      <button
                        type="button"
                        disabled={index === 0}
                        onClick={() => onMove(message.id, index - 1)}
                        title={t("moveUp")}
                        aria-label={t("moveUp")}
                        className={ACTION}
                      >
                        <ArrowUp aria-hidden />
                      </button>
                      <button
                        type="button"
                        disabled={index === messages.length - 1}
                        onClick={() => onMove(message.id, index + 1)}
                        title={t("moveDown")}
                        aria-label={t("moveDown")}
                        className={ACTION}
                      >
                        <ArrowDown aria-hidden />
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    onClick={() => onCancel(message.id)}
                    title={t("removeFromQueue")}
                    aria-label={t("removeFromQueue")}
                    className={ACTION}
                  >
                    <X aria-hidden />
                  </button>
                </div>
              </li>
            );
          })}
        </ol>
      )}

      {messages.length > 0 && (
        <div className="text-muted-foreground flex min-h-8 items-center gap-2 text-xs">
          <p role="status">
            {paused
              ? t("queuedPaused")
              : waitingForNetwork
                ? t("queuedWaitingForNetwork")
                : t("queuedSendsAfterCurrent")}
          </p>
          {paused && onResume && (
            <Button type="button" variant="outline" size="sm" onClick={onResume}>
              <Play aria-hidden className="size-3.5" />
              {t("resumeQueue")}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
