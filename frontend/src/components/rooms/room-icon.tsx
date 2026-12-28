"use client";

import { useTranslations } from "next-intl";
import { Globe, Hash, Lock } from "lucide-react";

import { PersonFace } from "@/components/chat/person-face";
import { cn } from "@/lib/utils";
import type { Room } from "@/types/room";

/** What kind of room this is: with one person, everybody's, a private or an open one. */
export function RoomIcon({ room, className }: { room: Room; className?: string }) {
  const t = useTranslations("rooms");
  if (room.direct)
    return <PersonFace person={room.direct} className="size-5 shrink-0 text-[8px]" />;
  if (room.is_global)
    return <Globe role="img" aria-label={t("global")} className={cn("shrink-0", className)} />;
  if (room.visibility === "private")
    return <Lock role="img" aria-label={t("private")} className={cn("shrink-0", className)} />;
  return <Hash className={cn("shrink-0", className)} aria-hidden />;
}
