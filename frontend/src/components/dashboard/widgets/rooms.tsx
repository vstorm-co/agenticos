"use client";

import { Hash, Lock } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { useRooms } from "@/hooks/use-rooms";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import type { Room } from "@/types/room";
import { WidgetFrame } from "../widget-frame";
import { WidgetEmptyBody, WidgetErrorBody, WidgetSkeleton } from "../widget-states";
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
export function RoomsWidget({ title, hint, seeAll, options }: DashboardWidgetProps) {
  const t = useTranslations("dashboard.widgets.rooms");
  const tRooms = useTranslations("rooms");
  const { rooms, isLoading, error, refetch } = useRooms();
  // The list also carries open rooms the reader may join; the card is about
  // the ones they are in, as the chat sidebar's Rooms section is.
  const mine = rooms
    .filter((room) => room.my_role !== null && !room.is_archived)
    .sort(waiting)
    .slice(0, SHOWN);

  return (
    <WidgetFrame title={title} hint={hint} seeAll={seeAll} options={options}>
      {isLoading ? (
        <WidgetSkeleton />
      ) : error ? (
        <WidgetErrorBody onRetry={() => refetch()} />
      ) : mine.length === 0 ? (
        <WidgetEmptyBody
          icon={Hash}
          title={t("empty.title")}
          description={t("empty.description")}
        />
      ) : (
        <ul className="space-y-1">
          {mine.map((room) => (
            <li key={room.id}>
              <Link
                href={`${ROUTES.CHAT}?id=${room.id}`}
                className="hover:bg-muted/60 focus-visible:ring-ring flex items-center gap-3 rounded-lg px-1 py-2.5 text-sm outline-none focus-visible:ring-2"
              >
                <span
                  className="bg-muted text-muted-foreground grid size-8 shrink-0 place-items-center rounded-full"
                  aria-hidden={room.visibility !== "private"}
                >
                  {room.visibility === "private" ? (
                    <Lock role="img" aria-label={tRooms("private")} className="size-4" />
                  ) : (
                    <Hash className="size-4" />
                  )}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="text-foreground block truncate font-medium">{room.name}</span>
                  <span className="text-muted-foreground block text-xs">
                    {tRooms("memberCount", { count: room.member_count })}
                  </span>
                </span>
                {room.unread_count > 0 && (
                  <span
                    role="status"
                    aria-label={tRooms(room.mentioned ? "unreadMentioned" : "unread", {
                      count: room.unread_count,
                    })}
                    className={cn(
                      "shrink-0 rounded-full px-1.5 text-xs leading-5 font-medium tabular-nums",
                      room.mentioned
                        ? "bg-action text-action-foreground"
                        : "bg-muted text-foreground",
                    )}
                  >
                    {room.unread_count}
                  </span>
                )}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </WidgetFrame>
  );
}
