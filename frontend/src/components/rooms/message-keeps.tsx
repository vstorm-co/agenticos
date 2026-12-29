"use client";

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Gavel, Pin } from "lucide-react";

import { useRoomActivity } from "@/hooks/use-room-activity";

import { RoomCallCard } from "./room-call-card";
import { RoomPollCard } from "./room-poll-card";
import { RoomTaskRow } from "./room-task-row";

const oneLine = (text: string) => text.split(/\s+/).filter(Boolean).join(" ");

/** A message's own words, unless they only spell out the poll or the call on the card below them. */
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
  const activity = useRoomActivity(roomId);
  const poll = activity.polls.find((one) => one.message_id === messageId);
  // The card says all the line does, and goes on saying it as people come and go.
  if (activity.calls.some((one) => one.message_id === messageId)) return null;
  const spelled = poll && [poll.question, ...poll.options.map((one) => `- ${one.text}`)].join(" ");
  return spelled && oneLine(spelled) === oneLine(content) ? null : children;
}

/** Under a message: that it is pinned or a decision, its poll, and the work made from it. */
export function MessageKeeps({
  roomId,
  messageId,
  content,
  readOnly = false,
}: {
  roomId: string;
  messageId: string;
  /** In an archived room nobody votes or moves a task. */
  readOnly?: boolean;
  /** What the message says, so a decision already in those words is not said twice. */
  content: string;
}) {
  const t = useTranslations("rooms.keeps");
  const activity = useRoomActivity(roomId);
  const here = (kept: { message_id: string }) => kept.message_id === messageId;
  const pin = activity.pins.find(here);
  const poll = activity.polls.find(here);
  const call = activity.calls.find(here);
  // The call's card says itself that its notes were kept.
  const decision = call?.notes ? undefined : activity.decisions.find(here);
  const tasks = activity.tasks.filter(here);
  if (!pin && !decision && !poll && !call && tasks.length === 0) return null;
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
      {call && <RoomCallCard roomId={roomId} held={call} />}
      {poll && <RoomPollCard roomId={roomId} poll={poll} readOnly={readOnly} />}
      {tasks.map((task) => (
        <RoomTaskRow key={task.task_id} roomId={roomId} task={task} readOnly={readOnly} />
      ))}
    </div>
  );
}
