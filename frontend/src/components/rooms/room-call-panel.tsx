"use client";

import { useEffect } from "react";
import { useTranslations } from "next-intl";
import { Phone } from "lucide-react";

import { Button } from "@/components/ui";
import { useRoomActivity } from "@/hooks/use-room-activity";
import { useAuthStore } from "@/stores/auth-store";
import { useRoomCallStore } from "@/stores/room-call-store";
import type { ChatPerson } from "@/types/conversation";
import type { Room } from "@/types/room";

import { CallClock, CallControls, CallFace } from "./call-parts";
import { Unreachable } from "./room-call-bar";
import { useJoinRoomCall } from "./room-call-button";

/**
 * The room's call, over its conversation and for everybody in the room: who
 * talks, since when, and one press to join. Somebody in it has its controls here.
 */
export function RoomCallPanel({ room }: { room: Room }) {
  const t = useTranslations("rooms.call");
  const { call } = useRoomActivity(room.id);
  const join = useJoinRoomCall(room);
  const store = useRoomCallStore();
  const { dock } = store;
  const me = useAuthStore((state) => state.user?.id);
  const inIt = store.room?.id === room.id;
  // While this is on screen the call does not also float over it.
  useEffect(() => {
    dock(room.id);
    return () => dock(null);
  }, [dock, room.id]);
  if (!inIt && !call) return null;
  // Somebody talking from two tabs is one person here.
  const present = new Map<string, ChatPerson>();
  for (const person of call?.people ?? []) present.set(person.user_id, person);
  if (inIt) for (const { person } of store.peers) present.set(person.user_id, person);
  const people = [...present.values()];
  const soundOf = (id: string) =>
    id === me ? store.mine : (store.peers.find((one) => one.person.user_id === id)?.stream ?? null);
  return (
    <section
      aria-label={t("in", { name: room.name })}
      data-room-keeps
      className="border-success/40 bg-success/10 flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b px-3 py-2 sm:px-5"
    >
      <span className="bg-success text-background relative grid size-7 shrink-0 place-items-center rounded-full">
        <span
          aria-hidden
          className="bg-success/50 absolute inset-0 rounded-full [animation-duration:2.4s] motion-safe:animate-ping"
        />
        <Phone className="relative size-3.5" aria-hidden />
      </span>
      <div className="min-w-0">
        <p className="flex items-baseline gap-2 text-sm font-semibold">
          {t("going")}
          {call && (
            <span className="text-muted-foreground text-xs font-normal">
              <CallClock startedAt={call.started_at} />
            </span>
          )}
        </p>
        <p role="status" className="text-muted-foreground truncate text-xs">
          {inIt && !store.joined
            ? t("connecting")
            : inIt && store.peers.length === 0
              ? t("alone")
              : t("people", { count: people.length })}
        </p>
      </div>
      <ul className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1.5">
        {people.map((person) => (
          <li key={person.user_id} className="flex min-w-0 items-center gap-1.5 text-xs">
            <CallFace
              person={person}
              stream={inIt ? soundOf(person.user_id) : null}
              silent={inIt && person.user_id === me && store.muted}
              className="size-5 text-[8px]"
            />
            <span className="truncate max-sm:sr-only">{person.name}</span>
          </li>
        ))}
      </ul>
      {inIt ? (
        <CallControls roomId={room.id} />
      ) : (
        !room.is_archived && (
          <Button size="sm" onClick={join} className="touch:min-h-11 shrink-0 gap-1.5">
            <Phone aria-hidden />
            {t("join")}
          </Button>
        )
      )}
      {inIt && <Unreachable />}
    </section>
  );
}
