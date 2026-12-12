"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui";
import { useCalendarSettings, useUpcomingMeetings } from "@/hooks/use-meetings";
import { getErrorMessage } from "@/lib/api-error";
import { ROUTES } from "@/lib/constants";
import type { UpcomingMeeting } from "@/lib/meetings-api";
import { formatDateTime } from "@/lib/utils";
import { useMeetingName } from "./meeting-status";

type Standing =
  | "scheduled"
  | "sent"
  | "skipped"
  | "cancelled"
  | "failed"
  | "ruleSends"
  | "declined"
  | "callCancelled";

const VARIANT: Record<Standing, BadgeProps["variant"]> = {
  scheduled: "success",
  sent: "success",
  ruleSends: "success",
  skipped: "secondary",
  cancelled: "secondary",
  declined: "secondary",
  callCancelled: "secondary",
  failed: "destructive",
};

/** Whether a bot goes to the call, from its join or else from the rule. */
function standing(call: UpcomingMeeting): Standing | null {
  if (call.cancelled && call.join?.status !== "sent") return "callCancelled";
  if (call.join) return call.join.status;
  if (call.declined) return "declined";
  return call.rule_sends_bot ? "ruleSends" : null;
}

/** One call on the calendar: when, who, whether a bot goes, and the controls to change that. */
export function UpcomingCall({ call }: { call: UpcomingMeeting }) {
  const t = useTranslations("meetings.calendar");
  const tErrors = useTranslations("errors");
  const locale = useLocale();
  const name = useMeetingName();
  const { send, skip } = useUpcomingMeetings();
  const { settings, follow: followOne } = useCalendarSettings();
  const shown = standing(call);
  const goes = shown === "scheduled" || shown === "ruleSends";
  const followed = !!call.series_key && !!settings?.series_keys.includes(call.series_key);
  const act = async (work: () => Promise<unknown>) => {
    try {
      await work();
    } catch (error) {
      toast.error(getErrorMessage(error, tErrors));
    }
  };
  const follow = () => {
    const seriesKey = call.series_key;
    if (!seriesKey) return;
    return act(() => followOne.mutateAsync({ seriesKey, follow: !followed }));
  };

  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 sm:px-5">
      <div className="min-w-0 flex-1">
        <p className="truncate font-medium">{name(call)}</p>
        <p className="text-muted-foreground text-xs tabular-nums">
          {t("when", {
            start: formatDateTime(call.starts_at, locale),
            count: call.attendees.length,
          })}
        </p>
        {call.join?.error && <p className="text-destructive-ink text-xs">{call.join.error}</p>}
      </div>
      {shown && <Badge variant={VARIANT[shown]}>{t(`standing.${shown}`)}</Badge>}
      {settings?.auto_join === "selected" && call.series_key && (
        <Button size="sm" variant="ghost" onClick={() => void follow()}>
          {followed ? t("unfollowSeries") : t("followSeries")}
        </Button>
      )}
      {call.join?.meeting_id ? (
        <Button asChild size="sm" variant="outline">
          <Link href={`${ROUTES.MEETINGS}/${call.join.meeting_id}`}>{t("openMeeting")}</Link>
        </Button>
      ) : shown === "callCancelled" ? null : goes ? (
        <Button
          size="sm"
          variant="outline"
          disabled={skip.isPending}
          onClick={() => void act(() => skip.mutateAsync(call.event_key))}
        >
          {t("skip")}
        </Button>
      ) : (
        <Button
          size="sm"
          disabled={send.isPending}
          onClick={() => void act(() => send.mutateAsync(call.event_key))}
        >
          {t("send")}
        </Button>
      )}
    </li>
  );
}
