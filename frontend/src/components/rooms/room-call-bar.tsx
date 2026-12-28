"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { useRoomActivity } from "@/hooks/use-room-activity";
import { roomHref } from "@/lib/room-links";
import { qk } from "@/lib/query-keys";
import { useRoomCallStore } from "@/stores/room-call-store";

import { CallClock, CallControls, CallFace } from "./call-parts";

const FACES = 4;

/**
 * The call the reader is in, on whatever page they are: it holds the sound, and
 * where the room itself is not on screen it floats over the page with who is
 * there, mute, notes and leave. In the room `RoomCallPanel` shows all of that.
 */
export function RoomCallBar() {
  const t = useTranslations("rooms.call");
  const { room, problem } = useRoomCallStore();
  useEffect(() => {
    if (problem === null) return;
    toast.error(typeof problem === "string" ? t(problem) : problem.refused);
    useRoomCallStore.setState({ problem: null });
  }, [problem, t]);
  // A page without this bar - an app opened on its own - could neither mute nor hang up.
  useEffect(
    () => () => {
      const { room: talking, leave, notes } = useRoomCallStore.getState();
      if (talking) leave(notes.saving);
    },
    [],
  );
  return room && <CallInProgress key={room.id} room={room} />;
}

function CallInProgress({ room }: { room: { id: string; name: string } }) {
  const { peers, news, leave, docked } = useRoomCallStore();
  const queryClient = useQueryClient();
  // The room's page may be closed: the call hears its news and reads it for its notes.
  useEffect(() => {
    void queryClient.invalidateQueries({ queryKey: qk.rooms.activityOf(room.id) });
  }, [news, room.id, queryClient]);
  // Closing the tab hangs up; the others would otherwise wait for its heartbeat to end.
  useEffect(() => {
    const hangUp = () => leave();
    window.addEventListener("pagehide", hangUp);
    return () => window.removeEventListener("pagehide", hangUp);
  }, [leave]);
  return (
    <>
      {docked !== room.id && <FloatingCall room={room} />}
      {peers.map((peer) => peer.stream && <PeerSound key={peer.peer} stream={peer.stream} />)}
    </>
  );
}

function FloatingCall({ room }: { room: { id: string; name: string } }) {
  const t = useTranslations("rooms.call");
  const { joined, peers } = useRoomCallStore();
  const { call } = useRoomActivity(room.id);
  return (
    <section
      aria-label={t("in", { name: room.name })}
      data-page-float="call"
      className="bg-popover fixed inset-x-3 bottom-[calc(5.5rem+var(--safe-bottom,0px))] z-40 mx-auto flex max-w-md flex-wrap items-center gap-3 rounded-[1.25rem] border p-3 ps-3.5 shadow-lg md:right-6 md:bottom-28 md:left-auto md:mx-0 md:w-96"
    >
      <span className="flex -space-x-1.5 empty:hidden" aria-hidden>
        {peers.slice(0, FACES).map(({ peer, person, stream }) => (
          <CallFace key={peer} person={person} stream={stream} className="size-5 text-[8px]" />
        ))}
      </span>
      <div className="min-w-0 flex-1">
        <Link
          href={roomHref(room.id)}
          className="block truncate text-sm font-medium hover:underline"
        >
          {room.name}
        </Link>
        <p className="text-muted-foreground flex gap-2 text-xs">
          {call && <CallClock startedAt={call.started_at} />}
          <span role="status" className="truncate">
            {!joined
              ? t("connecting")
              : peers.length === 0
                ? t("alone")
                : peers.map((peer) => peer.person.name).join(", ")}
          </span>
        </p>
      </div>
      <CallControls roomId={room.id} compact />
      <Unreachable />
    </section>
  );
}

/** Whom the reader cannot hear, and why. */
export function Unreachable() {
  const t = useTranslations("rooms.call");
  const { peers } = useRoomCallStore();
  const failed = peers.filter((peer) => peer.failed).map((peer) => peer.person.name);
  if (failed.length === 0) return null;
  return (
    <p role="alert" className="text-destructive-ink basis-full text-xs">
      {t("unreachable", { names: failed.join(", ") })}
    </p>
  );
}

function PeerSound({ stream }: { stream: MediaStream }) {
  const player = useRef<HTMLAudioElement>(null);
  useEffect(() => {
    player.current!.srcObject = stream;
  }, [stream]);
  // eslint-disable-next-line jsx-a11y/media-has-caption -- live speech between people, nothing to caption
  return <audio ref={player} autoPlay />;
}
