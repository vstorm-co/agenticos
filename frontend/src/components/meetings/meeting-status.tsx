"use client";

import { useTranslations } from "next-intl";

import { Badge, type BadgeProps } from "@/components/ui/badge";
import type { MeetingStatus } from "@/lib/meetings-api";

const VARIANT: Record<MeetingStatus, BadgeProps["variant"]> = {
  joining: "warning",
  waiting: "warning",
  in_call: "success",
  ended: "secondary",
  failed: "destructive",
};

/** Where the bot is: on its way in, waiting in the lobby, in the call, or gone. */
export function MeetingStatusBadge({ status }: { status: MeetingStatus }) {
  const t = useTranslations("meetings.status");
  return <Badge variant={VARIANT[status]}>{t(status)}</Badge>;
}

/** A meeting's name: its title, else which kind of call it was. */
export function useMeetingName() {
  const t = useTranslations("meetings");
  return (meeting: { title: string | null; platform: string }) =>
    meeting.title ?? t("untitled", { platform: meeting.platform });
}
