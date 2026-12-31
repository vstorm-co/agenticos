"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";

import { avatarInitials, avatarPalette } from "@/lib/avatar-color";
import { PersonFace } from "./person-face";
import { useRoomThreads } from "./room-threads";
import { useAuthStore } from "@/stores";
import { cn } from "@/lib/utils";
import type { ReactionGroup } from "@/types";

/** Up to this many reactors are shown as faces; more are a number. */
const FACES = 2;

interface ReactionChipsProps {
  groups: readonly ReactionGroup[];
  /** Toggle the reader's emoji; absent where the message cannot be reacted to. */
  onToggle: ((emoji: string) => void) | null;
  /** The reader's own message: the chips sit on its right-hand corner. */
  end?: boolean;
  className?: string;
}

/**
 * The emoji people put on a message, on the corner of its bubble.
 *
 * Who reacted is drawn as their faces while there are one or two of them - in a
 * room of people and agents "who liked it" says more than "how many" - and as a
 * number past that. A click adds the reader's own or takes it off.
 */
export function ReactionChips({ groups, onToggle, end = false, className }: ReactionChipsProps) {
  const t = useTranslations("chat.reactions");
  const reader = useAuthStore((state) => state.user);
  const people = [...(useRoomThreads()?.people?.values() ?? [])];
  // What was there when the message was drawn: only what is added after it lands.
  const [first] = useState(() => new Set(groups.map((group) => group.emoji)));
  if (groups.length === 0) return null;
  return (
    <div
      className={cn("flex flex-wrap gap-1", end ? "justify-end" : "justify-start", className)}
      data-reaction-chips
      role="group"
      aria-label={t("label")}
    >
      {groups.map((group) => {
        // Groups carry display names only. Only a group marked mine can use my profile.
        const mine =
          group.mine && reader
            ? group.count === 1
              ? 0
              : group.people.indexOf(reader.full_name || reader.email)
            : -1;
        const names = group.people.join(", ");
        const label = names
          ? t("chip", { emoji: group.emoji, count: group.count, names })
          : `${group.emoji} ${group.count}`;
        return (
          <button
            key={group.emoji}
            type="button"
            disabled={onToggle === null}
            onClick={() => onToggle?.(group.emoji)}
            aria-pressed={group.mine}
            aria-label={label}
            title={names || undefined}
            className={cn(
              "bg-background text-foreground inline-flex h-6 items-center gap-1 rounded-full border px-1.5 text-xs shadow-sm transition-colors",
              "enabled:hover:border-foreground/30 disabled:cursor-default",
              group.mine && "border-foreground/30 bg-muted",
            )}
          >
            <span
              aria-hidden
              data-reaction-new={first.has(group.emoji) ? undefined : ""}
              className="inline-block text-sm leading-none"
            >
              {group.emoji}
            </span>
            {group.count <= FACES && group.people.length === group.count ? (
              <span aria-hidden className="flex -space-x-1">
                {group.people.map((name, index) => {
                  // A name two people share says neither of them.
                  const [person, namesake] = people.filter((one) => one.name === name);
                  return person && !namesake ? (
                    <PersonFace
                      key={index}
                      person={person}
                      className="ring-background size-4 text-[7px] ring-1"
                    />
                  ) : (
                    <Face
                      key={index}
                      name={name}
                      palette={
                        reader && index === mine
                          ? avatarPalette(reader.id, reader.avatar_color)
                          : avatarPalette(name)
                      }
                    />
                  );
                })}
              </span>
            ) : (
              <span aria-hidden className="font-medium tabular-nums">
                {group.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

function Face({ name, palette }: { name: string; palette: ReturnType<typeof avatarPalette> }) {
  return (
    <span
      className={cn(
        "ring-background grid size-4 place-items-center rounded-full text-[7px] font-semibold ring-1",
        palette.bg,
        palette.fg,
      )}
    >
      {avatarInitials(name)}
    </span>
  );
}
