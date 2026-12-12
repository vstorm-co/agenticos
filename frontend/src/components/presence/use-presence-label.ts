"use client";

import { useFormatter, useTranslations } from "next-intl";

import type { PersonPresence } from "@/lib/presence-api";

/** The state in words: when a status ends, today by the clock and later by the date. */
export function usePresenceLabel(presence: PersonPresence | null): string | null {
  const t = useTranslations("presence");
  const format = useFormatter();
  if (presence === null) return null;
  if (!("until" in presence)) return t(presence.state);
  const until = new Date(presence.until);
  const today = until.toDateString() === new Date().toDateString();
  const status = t(presence.state, {
    until: format.dateTime(
      until,
      today
        ? { hour: "numeric", minute: "2-digit" }
        : { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" },
    ),
  });
  return presence.text ? t("withText", { status, text: presence.text }) : status;
}
