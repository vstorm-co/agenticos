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

/** Faces drawn before the rest is a number. */
const FACES = 5;

/**
 * The room's call, one pill over its conversation and for everybody in the room: who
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
      className="flex shrink-0 justify-center px-3 pt-2"
    >
      <div className="bg-card border-border flex min-h-11 max-w-full min-w-0 flex-wrap items-center justify-center gap-x-3 gap-y-2 rounded-3xl border py-1 ps-3 pe-1.5 shadow-sm">
        <ul className="flex shrink-0 items-center -space-x-1">
          {people.slice(0, FACES).map((person) => (
            <li key={person.user_id} title={person.name}>
              <CallFace
                person={person}
                stream={inIt ? soundOf(person.user_id) : null}
                silent={inIt && person.user_id === me && store.muted}
                className="ring-card size-6 text-[9px] ring-2"
              />
              <span className="sr-only">{person.name}</span>
            </li>
          ))}
        </ul>
        {people.length > FACES && (
          <span className="text-muted-foreground text-xs">+{people.length - FACES}</span>
        )}
        <p role="status" className="min-w-0 truncate text-sm font-medium">
          {inIt && !store.joined
            ? t("connecting")
            : inIt && store.peers.length === 0
              ? t("alone")
              : t("people", { count: people.length })}
        </p>
        {call && (
          <span className="text-muted-foreground text-xs">
            <CallClock startedAt={call.started_at} />
          </span>
        )}
        {inIt ? (
          <CallControls roomId={room.id} compact />
        ) : (
          !room.is_archived && (
            <Button size="sm" onClick={join} className="touch:min-h-11 shrink-0 gap-2 rounded-full">
              <Phone aria-hidden />
              {t("join")}
            </Button>
          )
        )}
        {inIt && <Unreachable />}
      </div>
    </section>
  );
}
