"use client";

import { useTranslations } from "next-intl";

import { Badge, EntityAvatar, Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import type { Participant } from "@/lib/meetings-api";

/** How many faces the header shows before the count says the rest. */
const FACES = 4;

/**
 * The people known to have been in the call, as faces beside the meeting's date: those
 * heard first, then those only invited. The faces open the list.
 */
export function MeetingPeople({ participants }: { participants: Participant[] }) {
  const t = useTranslations("meetings.participants");
  const people = [
    ...participants.filter((person) => !onlyInvited(person)),
    ...participants.filter(onlyInvited),
  ];
  if (people.length === 0) return null;

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="text-muted-foreground hover:text-foreground inline-flex items-center gap-2 text-sm"
        >
          <span className="flex -space-x-1.5" aria-hidden>
            {people.slice(0, FACES).map((person) => (
              <EntityAvatar
                key={person.id}
                seed={person.id}
                name={person.name}
                size="xs"
                ariaHidden
                className="ring-background ring-2"
              />
            ))}
          </span>
          {t("count", { count: people.length })}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80">
        <ul className="space-y-2 text-sm">
          {people.map((person) => (
            <li key={person.id} className="flex items-center gap-2">
              <EntityAvatar seed={person.id} name={person.name} size="sm" ariaHidden />
              <span className="min-w-0 flex-1 truncate">
                {person.name}
                {person.email && (
                  <span className="text-muted-foreground block truncate text-xs">
                    {person.email}
                  </span>
                )}
              </span>
              {onlyInvited(person) && (
                <Badge variant="outline" title={t("invitedHint")}>
                  {t("invited")}
                </Badge>
              )}
              {person.user_id && <Badge variant="secondary">{t("member")}</Badge>}
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  );
}

/** On the calendar's invitation and never heard: not known to have come. */
function onlyInvited(person: Participant): boolean {
  return person.source === "calendar" && person.speaker === null;
}
