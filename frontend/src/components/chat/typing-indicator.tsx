"use client";

import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";
import type { ChatPerson } from "@/types";
import { PersonFace } from "./person-face";

/**
 * Who else is writing a message in this chat, as a messenger says it: their
 * faces and three dots in a bubble; the names are read out and on hover. Empty when nobody is - the line
 * appears with the first keystroke heard and goes with the last.
 *
 * In a room it also says which agents are answering, as the room's own
 * status line does (#3902): somebody reading back up sees the work going on.
 *
 * The region itself is always there: a screen reader announces a change inside
 * a live region it already knows, and says nothing of one that mounts with its
 * text already in it.
 */
export function TypingIndicator({
  people,
  answering = [],
  className,
}: {
  people: ChatPerson[];
  /** The names of the agents answering in the room now. */
  answering?: string[];
  className?: string;
}) {
  const t = useTranslations("chat.room");
  const names = people.map((person) => person.name);

  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        "text-muted-foreground flex items-center gap-2 px-1 text-xs",
        (people.length > 0 || answering.length > 0) && "pb-1.5",
        className,
      )}
    >
      {people.length > 0 && (
        <>
          <span className="flex shrink-0 items-center" aria-hidden>
            {people.slice(0, 3).map((person, index) => (
              <PersonFace
                key={person.user_id}
                person={person}
                className={cn("ring-background size-6 text-[9px] ring-2", index > 0 && "-ml-1.5")}
              />
            ))}
          </span>
          <span
            className="bg-muted text-foreground -ms-1 inline-flex h-6 shrink-0 items-center rounded-full rounded-es-sm px-2.5"
            title={names.join(", ")}
            aria-hidden
          >
            <span className="typing-dots">
              <i />
              <i />
              <i />
            </span>
          </span>
          <span className="sr-only">
            {t("typing", { count: people.length, name: names.join(", ") })}
          </span>
        </>
      )}
      {people.length > 0 && answering.length > 0 && (
        <span className="bg-border h-3 w-px shrink-0" aria-hidden />
      )}
      {answering.length > 0 && (
        <>
          <span className="bg-success size-1.5 shrink-0 animate-pulse rounded-full" aria-hidden />
          <span className="min-w-0 truncate">
            {t("answering", { count: answering.length, name: answering.join(", ") })}
          </span>
        </>
      )}
    </div>
  );
}
