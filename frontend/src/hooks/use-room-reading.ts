"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ChatMessage } from "@/types";
import type { Room } from "@/types/room";

/**
 * Marks a room read only while its reader can see it. A message landing in a tab
 * behind another one is read once they come back, so nobody is told it was read.
 */
export function useReadWhenSeen(markRead: (id: string) => unknown): (id: string) => void {
  const waiting = useRef<string | null>(null);
  useEffect(() => {
    const seen = () => {
      if (document.visibilityState === "hidden" || waiting.current === null) return;
      const id = waiting.current;
      waiting.current = null;
      void markRead(id);
    };
    document.addEventListener("visibilitychange", seen);
    return () => document.removeEventListener("visibilitychange", seen);
  }, [markRead]);
  return useCallback(
    (id: string) => {
      if (document.visibilityState === "hidden") waiting.current = id;
      else void markRead(id);
    },
    [markRead],
  );
}

/** Messages after `since`, up to `until`, are the ones the reader comes to as new. */
interface Unread {
  room: string;
  since: number;
  until: number;
}

const newest = (messages: readonly ChatMessage[]) => messages.at(-1)?.timestamp.getTime() ?? 0;

/**
 * The first message the reader has not seen, for the line drawn above it.
 *
 * Settled as the room opens, before opening it marks it read, and again when they
 * come back to a tab that messages arrived in. What lands while they watch is not
 * new to them, and writing in the room says they are up to date.
 */
export function useFirstUnread(
  room: Room | undefined,
  messages: readonly ChatMessage[],
  { ready, myId }: { ready: boolean; myId: string | undefined },
): string | null {
  const [unread, setUnread] = useState<Unread | null>(null);
  // The room's own row moves on once the opening is recorded, so keep the first one.
  const [opened, setOpened] = useState<{ room: string; at: string | null } | null>(null);
  if (room && opened?.room !== room.id) {
    setOpened({ room: room.id, at: room.unread_count > 0 ? room.last_read_at : null });
    setUnread(null);
  }
  if (room && ready && messages.length > 0 && opened?.room === room.id && opened.at !== null) {
    setOpened({ ...opened, at: null });
    setUnread({ room: room.id, since: Date.parse(opened.at), until: newest(messages) });
  }

  const latest = useRef(messages);
  useEffect(() => {
    latest.current = messages;
  });
  const roomId = room?.id;
  useEffect(() => {
    if (roomId === undefined) return;
    let left: number | null = null;
    const turned = () => {
      const now = newest(latest.current);
      if (document.visibilityState === "hidden") left = now;
      else if (left !== null) {
        const since = left;
        left = null;
        if (now > since) setUnread({ room: roomId, since, until: now });
      }
    };
    document.addEventListener("visibilitychange", turned);
    return () => document.removeEventListener("visibilitychange", turned);
  }, [roomId]);

  if (!room || unread?.room !== room.id) return null;
  const { since, until } = unread;
  const mine = (message: ChatMessage) =>
    message.role === "user" && message.sender?.user_id === myId;
  // With the boundary still among the earlier pages, the first one loaded is not the first unread.
  if (!messages[0] || messages[0].timestamp.getTime() > since) return null;
  if (messages.some((message) => mine(message) && message.timestamp.getTime() > until)) return null;
  return (
    messages.find((message) => {
      const at = message.timestamp.getTime();
      return (
        at > since && at <= until && !message.roomEvent && !message.roomRemoved && !mine(message)
      );
    })?.id ?? null
  );
}
