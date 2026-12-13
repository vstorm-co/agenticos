"use client";

import { useMemo } from "react";
import Link from "next/link";
import { ChevronRight, Video } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { BrandIcon } from "@/components/icons/brand-icon";
import { ErrorState } from "@/components/states";
import {
  Button,
  DataTable,
  ListCard,
  ListCardEmpty,
  ListCardFootRow,
  type Column,
} from "@/components/ui";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useMeetings } from "@/hooks/use-meetings";
import { ROUTES } from "@/lib/constants";
import type { MeetingItem } from "@/lib/meetings-api";
import { formatDateTime } from "@/lib/utils";
import { MeetingStatusBadge, useMeetingName } from "./meeting-status";

/** The mark of the platform a meeting was on, in the 32px tile every table's first column has. */
export function PlatformMark({ platform }: { platform: string }) {
  return (
    <span className="bg-muted flex size-8 shrink-0 items-center justify-center rounded-lg">
      {platform === "teams" ? (
        <BrandIcon name="microsoftteams" aria-hidden className="size-4" />
      ) : platform === "google_meet" ? (
        <BrandIcon name="googlemeet" aria-hidden className="size-4" />
      ) : (
        <Video className="text-muted-foreground size-4" aria-hidden />
      )}
    </span>
  );
}

/** How long the bot was in the call, in whole minutes; nothing before it joined. */
function minutesIn(meeting: MeetingItem): number | null {
  if (!meeting.joined_at || !meeting.ended_at) return null;
  const ms = new Date(meeting.ended_at).getTime() - new Date(meeting.joined_at).getTime();
  return ms > 0 ? Math.max(1, Math.round(ms / 60_000)) : null;
}

/** The meetings the person may read, newest first, each opening its page. */
export function MeetingList() {
  const t = useTranslations("meetings");
  const tc = useTranslations("common");
  const locale = useLocale();
  const name = useMeetingName();
  const router = useRouter();
  const { meetings, total, hasMore, loadMore, isLoadingMore, isLoading, error, refetch } =
    useMeetings();
  const open = (meeting: MeetingItem) => router.push(`${ROUTES.MEETINGS}/${meeting.id}`);

  const columns = useMemo<Column<MeetingItem>[]>(
    () => [
      {
        key: "meeting",
        header: t("columns.meeting"),
        className: "w-full max-w-0 sm:w-[40%] pl-3 sm:pl-5",
        cell: (meeting) => (
          <div className="flex min-w-0 items-center gap-3">
            <PlatformMark platform={meeting.platform} />
            <div className="min-w-0">
              <p className="text-foreground truncate text-sm font-medium">{name(meeting)}</p>
              <p className="text-muted-foreground truncate text-xs">
                {t(`platform.${meeting.platform === "teams" ? "teams" : "google_meet"}`)}
                {!meeting.owned && <span> · {t("sharedWithYou")}</span>}
              </p>
            </div>
          </div>
        ),
      },
      {
        key: "status",
        header: t("columns.status"),
        className: "whitespace-nowrap",
        cell: (meeting) => <MeetingStatusBadge status={meeting.status} />,
      },
      {
        key: "lines",
        header: t("columns.lines"),
        align: "right",
        hideBelow: "md",
        cell: (meeting) => <span className="tabular-nums">{meeting.transcript_lines}</span>,
      },
      {
        key: "duration",
        header: t("columns.duration"),
        align: "right",
        hideBelow: "lg",
        cell: (meeting) => {
          const minutes = minutesIn(meeting);
          return (
            <span className="text-muted-foreground tabular-nums">
              {minutes === null ? "—" : t("minutes", { count: minutes })}
            </span>
          );
        },
      },
      {
        key: "date",
        header: t("columns.date"),
        hideBelow: "md",
        cell: (meeting) => (
          <span className="text-muted-foreground text-sm whitespace-nowrap">
            {formatDateTime(meeting.joined_at ?? meeting.created_at, locale)}
          </span>
        ),
      },
      {
        key: "open",
        header: "",
        align: "right",
        className: "w-0 px-1 sm:pe-5",
        cell: (meeting) => (
          <Button asChild variant="ghost" size="icon">
            <Link
              href={`${ROUTES.MEETINGS}/${meeting.id}`}
              aria-label={t("open", { name: name(meeting) })}
              onClick={(event) => event.stopPropagation()}
            >
              <ChevronRight className="rtl:rotate-180" aria-hidden />
            </Link>
          </Button>
        ),
      },
    ],
    [t, name, locale],
  );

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
      <DataTable<MeetingItem>
        fillHeight
        columns={columns}
        rows={meetings}
        getRowKey={(meeting) => meeting.id}
        loading={isLoading}
        onRowClick={open}
        error={
          error ? <ErrorState cta={{ label: tc("retry"), onClick: () => void refetch() }} /> : null
        }
        empty={<ListCardEmpty icon={Video} title={t("emptyTitle")} description={t("emptyBody")} />}
        className="rounded-none border-0 bg-transparent"
      />
      {hasMore && (
        <ListCardFootRow>
          <Button
            variant="outline"
            size="sm"
            className="touch:min-h-11"
            disabled={isLoadingMore}
            onClick={loadMore}
          >
            {t("loadMore")}
          </Button>
        </ListCardFootRow>
      )}
    </ListCard>
  );
}
