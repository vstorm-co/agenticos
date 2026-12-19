"use client";

import { useTranslations } from "next-intl";

import { PersonFace } from "@/components/chat/person-face";
import { Presence } from "@/components/presence/presence";
import { cn } from "@/lib/utils";
import type { ChatPerson } from "@/types";

/** Faces shown before the rest fold into a count. */
const FACES = 4;

/**
 * A few people's faces, overlapping, each with their presence and their card,
 * and a count for the rest. The sentence beside it says who they are, so the
 * count is not read out a second time.
 */
export function PeopleFaces({ people }: { people: ChatPerson[] }) {
  const t = useTranslations("people");
  const shown = people.slice(0, FACES);
  const more = people.length - shown.length;
  return (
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
        <span
          aria-hidden
          className="bg-muted text-muted-foreground ring-background -ml-1.5 grid h-6 min-w-6 place-items-center rounded-full px-1 text-[10px] font-medium ring-2"
        >
          {t("more", { count: more })}
        </span>
      )}
    </span>
  );
}
