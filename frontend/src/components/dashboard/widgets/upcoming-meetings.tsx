"use client";

import { CalendarDays } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { useUpcomingMeetings } from "@/hooks/use-meetings";
import type { UpcomingMeeting } from "@/lib/meetings-api";
import { formatDateTime } from "@/lib/utils";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import type { DashboardWidgetProps } from "./types";

/** Whether a bot is due for the call: sent or scheduled, or the rule will send one. */
function botGoes(call: UpcomingMeeting): boolean {
  if (call.join) return call.join.status === "scheduled" || call.join.status === "sent";
  return call.rule_sends_bot && !call.declined;
}

/** The next calls on the reader's calendars, and which of them get a bot (#2093). */
export function UpcomingMeetingsWidget({ title, hint, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.upcoming-meetings");
  const locale = useLocale();
  const { upcoming, isLoading, error, refetch } = useUpcomingMeetings();
  const calls = upcoming?.items.slice(0, 4) ?? [];
  // Each calendar that could not be read names itself once in `errors`.
  const failed = upcoming?.errors.length ?? 0;
  const unread = !!upcoming?.calendars && failed >= upcoming.calendars;

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={refetch} />
      ) : !upcoming?.calendars ? (
        <WidgetEmptyBody
          icon={CalendarDays}
          title={t("noCalendar.title")}
          description={t("noCalendar.description")}
        />
      ) : unread ? (
        <WidgetErrorBody onRetry={refetch} />
      ) : calls.length === 0 ? (
        <WidgetEmptyBody
          icon={CalendarDays}
          title={t("empty.title")}
          description={failed > 0 ? t("partial") : t("empty.description")}
        />
      ) : (
        <ul className="space-y-2">
          {failed > 0 && <li className="text-warning-ink text-xs">{t("partial")}</li>}
          {calls.map((call) => (
            <li key={call.event_key} className="flex items-center gap-3 text-sm">
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">
                  {call.title ?? t("untitled", { platform: call.platform })}
                </span>
                <span className="text-muted-foreground text-xs tabular-nums">
                  {formatDateTime(call.starts_at, locale)}
                </span>
              </span>
              <span className="text-muted-foreground shrink-0 text-xs">
                {botGoes(call) ? t("botGoes") : t("noBot")}
              </span>
            </li>
          ))}
        </ul>
      )}
    </WidgetFrame>
  );
}
