"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";

import { useRooms } from "@/hooks/use-rooms";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { pollBehindFeed } from "@/stores/live-feed-store";
import { useOrgStore } from "@/stores/org-store";

import { NavCount } from "./nav-count";

/** How many of the person's chats hold an answer they have not seen. */
export function UnreadChatsCount({ collapsed }: { collapsed: boolean }) {
  const t = useTranslations("nav");
  const org = useOrgStore((state) => state.activeOrgId);
  const { data } = useQuery({
    queryKey: qk.conversations.unreadCount(org),
    queryFn: ({ signal }) =>
      apiClient.get<{ count: number }>("/conversations/unread-count", {
        organizationId: org,
        signal,
      }),
    refetchInterval: pollBehindFeed(60_000),
  });
  const count = data?.count ?? 0;
  return <NavCount count={count} label={t("unreadChats", { count })} collapsed={collapsed} />;
}

/** How many messages wait in the person's rooms and direct messages, loud when one is for them. */
export function UnreadRoomsCount({ collapsed }: { collapsed: boolean }) {
  const t = useTranslations("nav");
  const { rooms } = useRooms();
  // A muted room still shows its own count, and calls nobody over.
  const live = rooms.filter((room) => !room.is_archived && !room.muted);
  const count = live.reduce((sum, room) => sum + room.unread_count, 0);
  return (
    <NavCount
      count={count}
      label={t("unreadRooms", { count })}
      collapsed={collapsed}
      loud={live.some((room) => room.mentioned && room.unread_count > 0)}
    />
  );
}
