"use client";

import Link from "next/link";
import { Video } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { ErrorState } from "@/components/states";
import { Button, ListCard, ListCardEmpty } from "@/components/ui";
import { useMeetings } from "@/hooks/use-meetings";
import { ROUTES } from "@/lib/constants";
import { formatDateTime } from "@/lib/utils";
import { MeetingStatusBadge, useMeetingName } from "./meeting-status";
import { MeetingListSkeleton } from "./meeting-skeletons";

/** The meetings the person may read, newest first, each opening its page. */
export function MeetingList() {
  const t = useTranslations("meetings");
  const tc = useTranslations("common");
  const locale = useLocale();
  const name = useMeetingName();
  const { meetings, total, hasMore, loadMore, isLoadingMore, isLoading, error, refetch } =
    useMeetings();

  return (
    <ListCard
      fill
      namedByPage
      title={t("title")}
      counted={isLoading || error ? null : t("count", { count: total })}
      empty={!isLoading && !error && meetings.length === 0}
      contentClassName="p-0"
      headerTour="meetings-list"
    >
      {error ? (
        <ErrorState cta={{ label: tc("retry"), onClick: () => void refetch() }} />
      ) : isLoading ? (
        <MeetingListSkeleton />
      ) : meetings.length === 0 ? (
        <ListCardEmpty icon={Video} title={t("emptyTitle")} description={t("emptyBody")} />
      ) : (
        <ul className="divide-border divide-y">
          {meetings.map((meeting) => (
            <li key={meeting.id}>
              <Link
                href={`${ROUTES.MEETINGS}/${meeting.id}`}
                className="hover:bg-muted/50 flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 sm:px-5"
              >
                <span className="min-w-0 flex-1 truncate font-medium">{name(meeting)}</span>
                <MeetingStatusBadge status={meeting.status} />
                <span className="text-muted-foreground text-xs tabular-nums">
                  {t("lines", { count: meeting.transcript_lines })}
                </span>
                <span className="text-muted-foreground w-36 text-right text-xs tabular-nums">
                  {formatDateTime(meeting.joined_at ?? meeting.created_at, locale)}
                </span>
              </Link>
            </li>
          ))}
          {hasMore && (
            <li className="px-4 py-3 sm:px-5">
              <Button
                variant="outline"
                size="sm"
                className="touch:min-h-11"
                disabled={isLoadingMore}
                onClick={loadMore}
              >
                {t("loadMore")}
              </Button>
            </li>
          )}
        </ul>
      )}
    </ListCard>
  );
}
