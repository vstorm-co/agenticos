"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Hash, Lock, MoreVertical, Settings2, UsersRound } from "lucide-react";

import { RoomMembersDialog } from "./room-members-dialog";
import { RoomSettingsDialog } from "./room-settings-dialog";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { PersonFace } from "@/components/chat/person-face";
import { cn } from "@/lib/utils";
import type { Room } from "@/types/room";

/** One of the reader's rooms: a click opens it, its menu reaches its people and settings. */
export function RoomRow({
  room,
  current,
  onOpen,
}: {
  room: Room;
  current: boolean;
  onOpen: () => void;
}) {
  const t = useTranslations("rooms");
  const [dialog, setDialog] = useState<"members" | "settings" | null>(null);
  // The dialogs are controlled and opened from the menu, so they only ever report closing.
  const close = () => setDialog(null);

  return (
    <li className="group relative">
      <button
        type="button"
        onClick={onOpen}
        aria-current={current ? "page" : undefined}
        className={cn(
          "hover:bg-muted/60 flex min-h-8 w-full min-w-0 items-center gap-2 rounded-md px-2 py-1 pr-9 text-left text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-2px]",
          current && "bg-muted font-medium",
        )}
      >
        {room.direct ? (
          <PersonFace person={room.direct} className="size-5 shrink-0 text-[8px]" />
        ) : room.visibility === "private" ? (
          <Lock
            role="img"
            aria-label={t("private")}
            className="text-muted-foreground size-3.5 shrink-0"
          />
        ) : (
          <Hash className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
        )}
        <span className="min-w-0 flex-1 truncate">{room.name}</span>
        {/* What arrived while the reader was elsewhere; not on the open room,
            which is being read as it arrives. */}
        {room.unread_count > 0 && !current && (
          <span
            role="status"
            aria-label={t(room.mentioned ? "unreadMentioned" : "unread", {
              count: room.unread_count,
            })}
            className={cn(
              "shrink-0 rounded-full px-1.5 text-xs leading-5 font-medium tabular-nums",
              room.mentioned ? "bg-action text-action-foreground" : "bg-muted text-foreground",
            )}
          >
            {room.mentioned && "@"}
            {room.unread_count}
          </span>
        )}
      </button>
      {/* Two people's conversation has nobody to add and nothing to set. */}
      {!room.direct && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              aria-label={t("options", { name: room.name })}
              className="text-muted-foreground hover:text-foreground touch:opacity-100 absolute top-1/2 right-1 h-7 w-7 -translate-y-1/2 p-0 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 data-[state=open]:opacity-100"
            >
              <MoreVertical className="h-4 w-4" aria-hidden />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent data-phone-actions align="end" className="w-max min-w-40">
            <DropdownMenuItem onSelect={() => setDialog("members")}>
              <UsersRound aria-hidden />
              {t("members")}
            </DropdownMenuItem>
            {room.my_role === "owner" && (
              <DropdownMenuItem onSelect={() => setDialog("settings")}>
                <Settings2 aria-hidden />
                {t("settings")}
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      {dialog === "members" && <RoomMembersDialog room={room} open onOpenChange={close} />}
      {dialog === "settings" && <RoomSettingsDialog room={room} open onOpenChange={close} />}
    </li>
  );
}
