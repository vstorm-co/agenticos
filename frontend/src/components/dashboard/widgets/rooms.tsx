"use client";

import { Hash, Lock } from "lucide-react";
import { useTranslations } from "next-intl";

import { useRooms } from "@/hooks/use-rooms";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { Room } from "@/types/room";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmpty, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
import { CardRows } from "../primitives/card-rows";
import type { DashboardWidgetProps } from "./types";

const SHOWN = 4;

/** What waits for the reader: rooms that name them first, then the most unread. */
function waiting(a: Room, b: Room): number {
  return (
    Number(b.mentioned) - Number(a.mentioned) ||
    b.unread_count - a.unread_count ||
    a.name.localeCompare(b.name)
  );
}

/** The reader's rooms, the ones with something new for them on top (#3902). */
export function RoomsWidget({ title, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.rooms");
  const tRooms = useTranslations("rooms");
  const { rooms, isLoading, error, refetch } = useRooms();
  const mine = rooms
    .filter((room) => room.my_role !== null && !room.is_archived)
    .sort(waiting)
    .slice(0, SHOWN);

  return (
    <WidgetFrame title={title} seeAll={seeAll} seeAllLabel={t("all")} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : mine.length === 0 ? (
        <WidgetEmpty widget="rooms" />
      ) : (
        <CardRows
          next="rooms"
          rows={mine.map((room) => ({
            id: room.id,
            mark: (
              <span className="bg-muted text-muted-foreground grid size-8 place-items-center rounded-full">
                {room.visibility === "private" ? (
                  <Lock className="size-4" />
                ) : (
                  <Hash className="size-4" />
                )}
              </span>
            ),
            title: room.name,
            sub: [
              room.visibility === "private" ? tRooms("private") : null,
              tRooms("memberCount", { count: room.member_count }),
            ]
              .filter(Boolean)
              .join(" · "),
            href: `${ROUTES.ROOM}?id=${room.id}`,
            end:
              room.unread_count > 0 ? (
                <span
                  role="status"
                  aria-label={tRooms(room.mentioned ? "unreadMentioned" : "unread", {
                    count: room.unread_count,
                  })}
                  className={cn(
                    "rounded-full px-2 text-xs leading-5 font-medium",
                    room.mentioned ? "bg-badge text-badge-foreground" : "bg-muted text-foreground",
                  )}
                >
                  {room.unread_count}
                </span>
              ) : null,
          }))}
        />
      )}
    </WidgetFrame>
  );
}
