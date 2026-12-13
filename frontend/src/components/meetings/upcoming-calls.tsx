"use client";

import { useState } from "react";
import { CalendarDays } from "lucide-react";
import { useTranslations } from "next-intl";

import { ErrorState } from "@/components/states";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  ListCard,
  ListCardEmpty,
} from "@/components/ui";
import { useUpcomingMeetings } from "@/hooks/use-meetings";
import { CalendarConnect } from "./calendar-connect";
import { CalendarRule } from "./calendar-rule";
import { UpcomingCallsSkeleton } from "./meeting-skeletons";
import { UpcomingCall } from "./upcoming-call";

/**
 * The calls on the person's connected calendars in the coming week (#2093): the
 * rule that sends bots on its own, and each call with the bot due for it.
 */
export function UpcomingCalls() {
  const t = useTranslations("meetings.calendar");
  const tc = useTranslations("common");
  const [connecting, setConnecting] = useState(false);
  const { upcoming, isLoading, error, refetch } = useUpcomingMeetings();
  const connected = !!upcoming && upcoming.calendars > 0;
  // Each calendar that could not be read names itself once in `errors`.
  const unread = connected && upcoming.errors.length >= upcoming.calendars;

  return (
    <>
      <ListCard
        fill
        namedByPage
        title={t("title")}
        counted={upcoming ? t("count", { count: upcoming.items.length }) : null}
        empty={!!upcoming && !connected}
        contentClassName="p-0"
      >
        {error ? (
          <ErrorState cta={{ label: tc("retry"), onClick: () => void refetch() }} />
        ) : isLoading || !upcoming ? (
          <UpcomingCallsSkeleton />
        ) : !connected ? (
          <ListCardEmpty
            icon={CalendarDays}
            title={t("noCalendarTitle")}
            description={t("noCalendarBody")}
            cta={{ label: t("connect"), onClick: () => setConnecting(true) }}
          />
        ) : (
          <>
            <CalendarRule />
            {upcoming.errors.length > 0 && (
              <Alert variant="warning" className="mx-4 mb-4 w-auto sm:mx-5">
                <AlertTitle>{unread ? t("noneRead") : t("failedRead")}</AlertTitle>
                <AlertDescription>
                  <ul>
                    {upcoming.errors.map((problem) => (
                      <li key={problem}>{problem}</li>
                    ))}
                  </ul>
                  <Button
                    size="sm"
                    variant="outline"
                    className="mt-2"
                    onClick={() => void refetch()}
                  >
                    {tc("retry")}
                  </Button>
                </AlertDescription>
              </Alert>
            )}
            {upcoming.incomplete > 0 && (
              <Alert variant="info" className="mx-4 mb-4 w-auto sm:mx-5">
                <AlertDescription>
                  {t("readPartly", { count: upcoming.incomplete })}
                </AlertDescription>
              </Alert>
            )}
            {unread ? null : upcoming.items.length === 0 ? (
              <ListCardEmpty
                icon={CalendarDays}
                title={t("emptyTitle")}
                description={t("emptyBody")}
              />
            ) : (
              <ul className="divide-border border-border divide-y border-t">
                {upcoming.items.map((call) => (
                  <UpcomingCall key={call.event_key} call={call} />
                ))}
              </ul>
            )}
          </>
        )}
      </ListCard>
      <CalendarConnect open={connecting} onOpenChange={setConnecting} />
    </>
  );
}
