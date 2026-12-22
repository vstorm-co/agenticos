"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Gavel, Pin } from "lucide-react";

import { useRoomActivity } from "@/hooks/use-room-activity";

import { RoomPollCard } from "./room-poll-card";
import { RoomTaskRow } from "./room-task-row";

const oneLine = (text: string) => text.split(/\s+/).filter(Boolean).join(" ");

/** A message's own words, unless they only spell out the poll on the card below them. */
export function MessageWords({
  roomId,
  messageId,
  content,
  children,
}: {
  roomId: string;
  messageId: string;
  content: string;
  children: ReactNode;
}) {
  const poll = useRoomActivity(roomId).polls.find((one) => one.message_id === messageId);
  const spelled = poll && [poll.question, ...poll.options.map((one) => `- ${one.text}`)].join(" ");
  return spelled && oneLine(spelled) === oneLine(content) ? null : children;
}

/** Under a message: that it is pinned or a decision, its poll, and the work made from it. */
export function MessageKeeps({
  roomId,
  messageId,
  content,
}: {
  roomId: string;
  messageId: string;
  /** What the message says, so a decision already in those words is not said twice. */
  content: string;
}) {
  const t = useTranslations("rooms.keeps");
  const activity = useRoomActivity(roomId);
  const here = (kept: { message_id: string }) => kept.message_id === messageId;
  const pin = activity.pins.find(here);
  const decision = activity.decisions.find(here);
  const poll = activity.polls.find(here);
  const tasks = activity.tasks.filter(here);
  if (!pin && !decision && !poll && tasks.length === 0) return null;
  return (
    <div data-message-keeps className="max-w-xl space-y-1 pt-1">
      {pin && (
        <p className="text-muted-foreground flex items-center gap-1.5 text-xs">
          <Pin className="size-3.5 shrink-0" aria-hidden />
          {pin.marked_by ? t("by.pin", { name: pin.marked_by.name }) : t("pinned")}
        </p>
      )}
      {decision && (
        <p className="flex items-start gap-1.5 text-sm">
          <Gavel className="text-muted-foreground mt-0.5 size-3.5 shrink-0" aria-hidden />
          <span className="min-w-0 wrap-anywhere">
            {oneLine(content).includes(oneLine(decision.text)) ? (
              <span className="font-medium">{t("decision")}</span>
            ) : (
              <>
                <span className="font-medium">{t("decided")}</span> {decision.text}
              </>
            )}
          </span>
        </p>
      )}
      {poll && <RoomPollCard roomId={roomId} poll={poll} />}
      {tasks.map((task) => (
        <RoomTaskRow key={task.task_id} roomId={roomId} task={task} />
      ))}
    </div>
  );
}
