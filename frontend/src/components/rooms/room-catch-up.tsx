"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { X } from "lucide-react";

import { Button } from "@/components/ui";
import { useRoomActivity, useRoomCatchUp } from "@/hooks/use-room-activity";
import type { Room } from "@/types/room";

import { MessageRefRow } from "./message-ref-row";
import { RoomPollCard } from "./room-poll-card";
import { RoomTaskRow } from "./room-task-row";

/** Fewer unread than this is read as fast as a digest of it, unless they were away long. */
const MANY = 10;
const LONG_MS = 8 * 60 * 60 * 1000;
const LISTED = 3;

function sinceWhen(room: Room): string | null {
  if (room.last_read_at === null || room.unread_count === 0) return null;
  const away = Date.now() - Date.parse(room.last_read_at);
  return room.unread_count >= MANY || away >= LONG_MS ? room.last_read_at : null;
}

/**
 * What happened while the reader was away: decided, asked of them, shared.
 *
 * Mounted per room (`key`), so what counts as "away" is settled as the room opens,
 * before opening it marks it read. Quoted from the room; no model writes it.
 */
export function RoomCatchUp({ room }: { room: Room }) {
  const t = useTranslations("rooms.missed");
  const [since] = useState(() => sinceWhen(room));
  const [dismissed, setDismissed] = useState(false);
  const missed = useRoomCatchUp(room.id, since);
  // Read live, so a vote or a finished task here shows as it does under its message.
  const now = useRoomActivity(room.id);
  if (dismissed || !missed || missed.message_count === 0) return null;
  const named = missed.for_you.slice(0, LISTED);
  const decided = missed.decisions.slice(0, LISTED);
  const files = missed.files.slice(0, LISTED);
  const tasks = now.tasks.filter((task) =>
    missed.tasks.some((asked) => asked.task_id === task.task_id),
  );
  const polls = now.polls
    .filter((poll) => missed.polls.some((asked) => asked.message_id === poll.message_id))
    .slice(0, 1);
  return (
    <section
      aria-labelledby="room-missed"
      className="bg-card border-border mx-auto mb-4 w-full max-w-2xl space-y-3 rounded-2xl border p-4"
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <h2 id="room-missed" className="text-sm font-semibold">
            {t("title")}
          </h2>
          <p className="text-muted-foreground text-xs">
            {t("counts", { messages: missed.message_count, people: missed.people.length })}
          </p>
        </div>
        <Button
          size="sm"
          variant="ghost"
          aria-label={t("dismiss")}
          onClick={() => setDismissed(true)}
          className="touch:size-11 size-8 shrink-0 rounded-full p-0"
        >
          <X className="size-4" aria-hidden />
        </Button>
      </div>
      {(named.length > 0 || tasks.length > 0 || polls.length > 0) && (
        <Part label={t("forYou")}>
          <ul>
            {named.map((hit) => (
              <MessageRefRow key={hit.message_id} roomId={room.id} of={hit} text={hit.excerpt} />
            ))}
          </ul>
          {tasks.map((task) => (
            <RoomTaskRow key={task.task_id} roomId={room.id} task={task} />
          ))}
          {polls.map((poll) => (
            <RoomPollCard key={poll.message_id} roomId={room.id} poll={poll} />
          ))}
        </Part>
      )}
      {decided.length > 0 && (
        <Part label={t("decided")}>
          <ul>
            {decided.map((mark) => (
              <MessageRefRow key={mark.message_id} roomId={room.id} of={mark} text={mark.text} />
            ))}
          </ul>
        </Part>
      )}
      {files.length > 0 && (
        <Part label={t("files")}>
          <ul>
            {files.map((hit) => (
              <MessageRefRow
                key={hit.message_id}
                roomId={room.id}
                of={hit}
                text={hit.files.join(", ")}
              />
            ))}
          </ul>
        </Part>
      )}
    </section>
  );
}

function Part({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <h3 className="text-muted-foreground text-xs font-medium">{label}</h3>
      {children}
    </div>
  );
}
