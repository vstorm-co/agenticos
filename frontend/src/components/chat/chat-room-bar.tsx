"use client";

import { useTranslations } from "next-intl";

import { Presence } from "@/components/presence/presence";
import { cn } from "@/lib/utils";
import type { ChatPerson } from "@/types";
import { PersonFace } from "./person-face";

/** Faces shown before the rest of the room folds into a count. */
const FACES = 4;

interface ChatRoomBarProps {
  /** Who has the conversation open, the reader included. */
  present: ChatPerson[];
  /** The reader's own id, so they are listed last and as "you". */
  meId: string | undefined;
  className?: string;
}

/**
 * Who else is in this conversation right now, over the top of it.
 *
 * Drawn only when somebody else is: a chat the reader has to themselves needs no
 * bar saying so. Each face carries the person's presence, so somebody here in
 * focus shows it the way they do everywhere else, and opens their card. Sharing with somebody new is the chat menu's: an Invite
 * beside the people already here read as inviting them again.
 */
export function ChatRoomBar({ present, meId, className }: ChatRoomBarProps) {
  const t = useTranslations("chat.room");
  const others = present.filter((person) => person.user_id !== meId);
  if (others.length === 0) return null;

  const shown = others.slice(0, FACES);
  const more = others.length - shown.length;
  const names = others.map((person) => person.name);

  return (
    <div
      className={cn(
        "bg-background/85 border-border/60 flex items-center gap-3 rounded-xl border px-3 py-1.5 backdrop-blur",
        className,
      )}
    >
      <span className="flex shrink-0 items-center">
        {shown.map((person, index) => (
          <Presence
            key={person.user_id}
            kind="person"
            userId={person.user_id}
            card={{ name: person.name }}
            className={cn(index > 0 && "-ml-1.5")}
          >
            <PersonFace person={person} className="ring-background h-6 w-6 text-[9px] ring-2" />
          </Presence>
        ))}
        {more > 0 && (
          // The sentence beside it already says how many are here.
          <span
            aria-hidden
            className="bg-muted text-muted-foreground ring-background -ml-1.5 grid h-6 min-w-6 place-items-center rounded-full px-1 text-[10px] font-medium ring-2"
          >
            {t("more", { count: more })}
          </span>
        )}
      </span>
      <span
        className="text-muted-foreground min-w-0 flex-1 truncate text-xs"
        title={names.join(", ")}
      >
        {/* `name` is read only for one other person, when the list is their name. */}
        {t("here", { count: others.length, name: names.join(", ") })}
      </span>
    </div>
  );
}
