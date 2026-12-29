"use client";

import { useLocale, useTranslations } from "next-intl";

import type { ChatMessage } from "@/types";

const NAMED = 3;

/** That people joined or left, said by the room in one quiet line however many they are. */
export function RoomEventLine({ messages }: { messages: ChatMessage[] }) {
  const t = useTranslations("rooms.events");
  const locale = useLocale();
  const event = messages[0]?.roomEvent;
  if (!event) return null;
  const names = messages.map((message) => message.sender?.name ?? t("somebody"));
  const more = names.length - NAMED;
  // One left over takes no more room by name than as "1 more".
  const listed = more > 1 ? [...names.slice(0, NAMED), t("more", { count: more })] : names;
  return (
    <p
      data-room-event={event}
      className="text-muted-foreground flex justify-center px-4 py-1.5 text-center text-xs wrap-anywhere"
    >
      {t(event, {
        names: new Intl.ListFormat(locale, { type: "conjunction" }).format(listed),
        count: names.length,
      })}
    </p>
  );
}

/**
 * The run of same events starting here, or `null` inside one already drawn.
 *
 * Twenty people arriving with a directory sync are one line, not twenty.
 */
export function eventRun(messages: ChatMessage[], index: number): ChatMessage[] | null {
  const event = messages[index]?.roomEvent;
  if (messages[index - 1]?.roomEvent === event) return null;
  const end = messages.findIndex((message, at) => at > index && message.roomEvent !== event);
  return messages.slice(index, end === -1 ? undefined : end);
}
