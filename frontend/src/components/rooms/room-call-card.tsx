"use client";

import { useTranslations } from "next-intl";
import { Phone } from "lucide-react";

import { PersonFace } from "@/components/chat/person-face";
import { useRoomActivity } from "@/hooks/use-room-activity";
import type { RoomCallHeld } from "@/types/room-activity";

import { CallClock } from "./call-parts";
import { RoomCard } from "./room-card";

const FACES = 5;

/** A call in its place in the conversation: that it began, who took part, how long, what was noted. */
export function RoomCallCard({ roomId, held }: { roomId: string; held: RoomCallHeld }) {
  const t = useTranslations("rooms.call");
  const live = useRoomActivity(roomId).call?.id === held.id;
  const title = live ? t("going") : t("over");
  return (
    <RoomCard
      icon={Phone}
      label={title}
      title={title}
      live={live}
      data-room-call={live ? "live" : "over"}
      detail={
        <>
          {live ? (
            <CallClock startedAt={held.started_at} />
          ) : (
            held.minutes !== null && t("lasted", { minutes: held.minutes })
          )}
          {(live || held.minutes !== null) && " · "}
          {held.people.map((person) => person.name).join(", ")}
        </>
      }
      aside={
        <span className="flex shrink-0 -space-x-1 max-sm:hidden" aria-hidden>
          {held.people.slice(0, FACES).map((person) => (
            <PersonFace
              key={person.user_id}
              person={person}
              className="ring-card size-5 text-[8px] ring-2"
            />
          ))}
        </span>
      }
    >
      {!live && held.notes && (
        <div className="border-border border-t px-4 py-3">
          <h5 className="text-muted-foreground text-xs font-medium">{t("notesKept")}</h5>
          <p className="mt-1 text-sm leading-relaxed wrap-anywhere whitespace-pre-wrap">
            {held.notes}
          </p>
        </div>
      )}
    </RoomCard>
  );
}
