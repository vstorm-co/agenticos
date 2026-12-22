"use client";

import { useTranslations } from "next-intl";
import { Phone } from "lucide-react";

import { Button } from "@/components/ui";
import { usePublicConfig } from "@/components/public-config/public-config-provider";
import { useRoomActivity } from "@/hooks/use-room-activity";
import { useAuthStore } from "@/stores/auth-store";
import { useOrgStore } from "@/stores/org-store";
import { useRoomCallStore } from "@/stores/room-call-store";
import type { Room } from "@/types/room";

/** Joins the room's call or starts one, straight away: nothing is arranged first. */
export function useJoinRoomCall(room: Room) {
  const { wsUrl } = usePublicConfig();
  const orgId = useOrgStore((state) => state.activeOrgId);
  const join = useRoomCallStore((state) => state.join);
  return () =>
    void join(
      { id: room.id, name: room.name },
      `${wsUrl}/api/v1/ws/agent${orgId ? `?organization_id=${encodeURIComponent(orgId)}` : ""}`,
      useAuthStore.getState().accessToken,
    );
}

export function RoomCallButton({ room }: { room: Room }) {
  const t = useTranslations("rooms.call");
  const join = useJoinRoomCall(room);
  const inIt = useRoomCallStore((state) => state.room?.id === room.id);
  const { call } = useRoomActivity(room.id);
  if (inIt) return null;
  const people = call?.people.length ?? 0;
  return (
    <Button
      variant={people > 0 ? "default" : "ghost"}
      size="sm"
      aria-label={people > 0 ? t("joinWith", { count: people }) : t("start")}
      title={people > 0 ? call!.people.map((person) => person.name).join(", ") : t("start")}
      onClick={join}
      className={people > 0 ? "shrink-0 gap-1.5" : "text-muted-foreground size-8 shrink-0 p-0"}
    >
      <Phone className="size-4" aria-hidden />
      {people > 0 && <span aria-hidden>{t("join")}</span>}
    </Button>
  );
}
