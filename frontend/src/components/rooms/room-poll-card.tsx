"use client";

import { useTranslations } from "next-intl";
import { Check } from "lucide-react";

import { PersonFace } from "@/components/chat/person-face";
import { Button } from "@/components/ui";
import { useRoomActivityActions } from "@/hooks/use-room-activity";
import { cn } from "@/lib/utils";
import type { RoomPoll } from "@/types/room-activity";

const FACES = 4;

/** A question to the room. A press votes, a second takes it back; everybody sees who chose what. */
export function RoomPollCard({
  roomId,
  poll,
  readOnly = false,
  framed = true,
}: {
  roomId: string;
  poll: RoomPoll;
  readOnly?: boolean;
  /** Without a frame of its own, inside something that has one. */
  framed?: boolean;
}) {
  const t = useTranslations("rooms.poll");
  const { vote, closePoll } = useRoomActivityActions(roomId);
  const voters = new Set(
    poll.options.flatMap((option) => option.voters.map((person) => person.user_id)),
  );
  const most = Math.max(1, ...poll.options.map((option) => option.voters.length));
  const locked = readOnly || poll.closed;
  const choose = (index: number) => {
    const mine = poll.my_choices;
    const without = mine.filter((choice) => choice !== index);
    const choices =
      without.length < mine.length ? without : poll.multiple ? [...mine, index] : [index];
    vote.mutate({ id: poll.message_id, choices });
  };
  return (
    <section
      aria-label={poll.question}
      className={cn(
        "mt-1 w-full max-w-md space-y-1.5",
        framed && "border-border rounded-xl border p-3",
      )}
    >
      <h4 className="text-sm font-medium wrap-anywhere">{poll.question}</h4>
      {poll.options.map((option, index) => {
        const mine = poll.my_choices.includes(index);
        return (
          <button
            key={index}
            type="button"
            aria-pressed={mine}
            disabled={locked || vote.isPending}
            onClick={() => choose(index)}
            className="border-border focus-visible:ring-ring touch:min-h-11 enabled:hover:border-foreground/40 relative flex min-h-9 w-full items-center gap-2 overflow-hidden rounded-lg border px-2.5 py-1.5 text-start text-sm focus-visible:ring-2 focus-visible:outline-none"
          >
            <span
              aria-hidden
              className="bg-control absolute inset-y-0 start-0 transition-[width]"
              style={{ width: `${(option.voters.length / most) * 100}%` }}
            />
            <Check className={cn("relative size-4 shrink-0", !mine && "invisible")} aria-hidden />
            <span className="relative min-w-0 flex-1 wrap-anywhere">{option.text}</span>
            <span className="relative flex shrink-0 items-center gap-1.5">
              <span aria-hidden className="flex -space-x-1">
                {option.voters.slice(0, FACES).map((person) => (
                  <PersonFace
                    key={person.user_id}
                    person={person}
                    className="ring-background size-5 text-[8px] ring-2"
                  />
                ))}
              </span>
              <span className="text-xs tabular-nums">
                <span aria-hidden>{option.voters.length}</span>
                <span className="sr-only">
                  {t("chosenBy", {
                    count: option.voters.length,
                    names: option.voters.map((person) => person.name).join(", "),
                  })}
                </span>
              </span>
            </span>
          </button>
        );
      })}
      <div className="text-muted-foreground flex min-h-7 items-center gap-2 text-xs">
        <span className="flex-1">
          {t("voted", { count: voters.size })}
          {poll.closed ? ` · ${t("closed")}` : poll.multiple ? ` · ${t("several")}` : ""}
        </span>
        {poll.can_close && !locked && (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={closePoll.isPending}
            onClick={() => closePoll.mutate(poll.message_id)}
          >
            {t("close")}
          </Button>
        )}
      </div>
    </section>
  );
}
