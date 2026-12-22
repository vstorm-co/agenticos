"use client";

import { useTranslations } from "next-intl";
import { ChartBarBig, Check } from "lucide-react";

import { PersonFace } from "@/components/chat/person-face";
import { Button } from "@/components/ui";
import { useRoomActivityActions } from "@/hooks/use-room-activity";
import { cn } from "@/lib/utils";
import type { RoomPoll } from "@/types/room-activity";

import { RoomCard } from "./room-card";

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
  const most = Math.max(...poll.options.map((option) => option.voters.length));
  const locked = readOnly || poll.closed;
  const choose = (index: number) => {
    const mine = poll.my_choices;
    const without = mine.filter((choice) => choice !== index);
    const choices =
      without.length < mine.length ? without : poll.multiple ? [...mine, index] : [index];
    vote.mutate({ id: poll.message_id, choices });
  };
  const answers = (
    <div className={cn("space-y-1", framed && "px-2 pb-2")}>
      {poll.options.map((option, index) => {
        const mine = poll.my_choices.includes(index);
        const count = option.voters.length;
        const share = voters.size ? Math.round((count / voters.size) * 100) : 0;
        const won = poll.closed && count > 0 && count === most;
        return (
          <button
            key={index}
            type="button"
            aria-pressed={mine}
            disabled={locked || vote.isPending}
            onClick={() => choose(index)}
            className="enabled:hover:bg-control/60 focus-visible:ring-ring touch:min-h-11 flex w-full items-start gap-2.5 rounded-lg px-2 py-1.5 text-start text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none"
          >
            <span
              aria-hidden
              className={cn(
                "mt-0.5 grid size-4 shrink-0 place-items-center border",
                poll.multiple ? "rounded" : "rounded-full",
                mine ? "border-foreground bg-foreground text-background" : "border-foreground/40",
                poll.closed && !mine && "invisible",
              )}
            >
              {mine && <Check className="size-3" />}
            </span>
            <span className="min-w-0 flex-1 space-y-1.5">
              <span className="flex min-h-5 items-center gap-2">
                <span className={cn("min-w-0 flex-1 wrap-anywhere", won && "font-semibold")}>
                  {option.text}
                </span>
                <span aria-hidden className="flex shrink-0 -space-x-1">
                  {option.voters.slice(0, FACES).map((person) => (
                    <PersonFace
                      key={person.user_id}
                      person={person}
                      className="ring-card size-5 text-[8px] ring-2"
                    />
                  ))}
                </span>
                <span
                  aria-hidden
                  className="text-muted-foreground w-9 shrink-0 text-end text-xs tabular-nums"
                >
                  {share}%
                </span>
                <span className="sr-only">
                  {t("chosenBy", {
                    count,
                    names: option.voters.map((person) => person.name).join(", "),
                  })}
                </span>
              </span>
              <span aria-hidden className="bg-control block h-1.5 overflow-hidden rounded-full">
                <span
                  className={cn(
                    "block h-full rounded-full transition-[width]",
                    mine || won ? "bg-foreground" : "bg-foreground/40",
                  )}
                  style={{ width: `${share}%` }}
                />
              </span>
            </span>
          </button>
        );
      })}
    </div>
  );
  const standing = `${t("voted", { count: voters.size })}${
    poll.closed ? ` · ${t("closed")}` : poll.multiple ? ` · ${t("several")}` : ""
  }`;
  const end = poll.can_close && !locked && (
    <Button
      type="button"
      size="sm"
      variant="ghost"
      disabled={closePoll.isPending}
      onClick={() => closePoll.mutate(poll.message_id)}
    >
      {t("close")}
    </Button>
  );
  if (framed)
    return (
      <RoomCard
        icon={ChartBarBig}
        label={poll.question}
        title={poll.question}
        detail={standing}
        aside={end}
      >
        {answers}
      </RoomCard>
    );
  return (
    <section aria-label={poll.question} className="w-full space-y-1.5">
      <h4 className="text-sm font-medium wrap-anywhere">{poll.question}</h4>
      {answers}
      <div className="text-muted-foreground flex min-h-7 items-center gap-2 text-xs">
        <span className="flex-1">{standing}</span>
        {end}
      </div>
    </section>
  );
}
