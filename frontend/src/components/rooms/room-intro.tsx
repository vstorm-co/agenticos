"use client";

import { useTranslations } from "next-intl";

import { PersonFace } from "@/components/chat/person-face";
import type { Room } from "@/types/room";

import { RoomIcon } from "./room-icon";

/** Over a room's first message: which room this is and what it is for. */
export function RoomIntro({ room }: { room: Room }) {
  const t = useTranslations("rooms.intro");
  return (
    <div data-room-intro className="space-y-1 pt-6 pb-3">
      {room.direct ? (
        <PersonFace person={room.direct} className="mb-3 size-14 text-xl" />
      ) : (
        <span className="bg-control mb-3 grid size-14 place-items-center rounded-2xl">
          <RoomIcon room={room} className="size-6" />
        </span>
      )}
      <p className="text-2xl font-semibold tracking-tight wrap-anywhere">{room.name}</p>
      <p className="text-muted-foreground max-w-prose text-sm wrap-anywhere">
        {room.direct ? t("direct", { name: room.direct.name }) : (room.description ?? t("room"))}
      </p>
    </div>
  );
}
