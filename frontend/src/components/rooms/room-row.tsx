"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Bell, BellOff, MoreVertical, Phone, Settings2, UsersRound } from "lucide-react";

import { RoomIcon } from "./room-icon";
import { RoomMembersDialog } from "./room-members-dialog";
import { RoomSettingsDialog } from "./room-settings-dialog";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { useRoomActions } from "@/hooks/use-rooms";
import { useRowPress } from "@/hooks/use-row-press";
import { cn } from "@/lib/utils";
import type { Room } from "@/types/room";

/**
 * What a row says beside its name: that people talk there now, and what arrived
 * while the reader was elsewhere. The open one is being read as it arrives.
 */
export function RowNews({ room, current }: { room: Room; current: boolean }) {
  const t = useTranslations("rooms");
  return (
    <>
      {room.call_count > 0 && (
        <span
          role="img"
          aria-label={t("call.inRow", { count: room.call_count })}
          title={t("call.inRow", { count: room.call_count })}
          className="text-success-ink flex shrink-0 items-center gap-1 text-xs font-medium tabular-nums"
        >
          <Phone className="size-3.5 motion-safe:animate-pulse" aria-hidden />
          {room.call_count}
        </span>
      )}
      {room.unread_count > 0 && !current && (
        <span
          role="status"
          aria-label={t(room.mentioned ? "unreadMentioned" : "unread", {
            count: room.unread_count,
          })}
          className={cn(
            "shrink-0 rounded-full px-1.5 text-xs leading-5 font-semibold tabular-nums",
            room.mentioned ? "bg-badge text-badge-foreground" : "bg-foreground/15 text-foreground",
          )}
        >
          {room.mentioned && "@"}
          {room.unread_count}
        </span>
      )}
    </>
  );
}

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
  const [menu, setMenu] = useState(false);
  const press = useRowPress(() => setMenu(!room.direct));
  const { mute } = useRoomActions();
  // The dialogs are controlled and opened from the menu, so they only ever report closing.
  const close = () => setDialog(null);

  return (
    <li className="group relative" {...press}>
      <button
        type="button"
        onClick={onOpen}
        aria-current={current ? "page" : undefined}
        className={cn(
          "hover:bg-foreground/5 touch:min-h-11 flex min-h-9 w-full min-w-0 items-center gap-2 rounded-lg px-2 py-1 text-left text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-2px] max-md:min-h-13 max-md:gap-3 max-md:text-base",
          current && "bg-accent hover:bg-accent font-medium",
          room.unread_count > 0 && !current && "font-semibold",
          // The menu takes the count's place, so the count stands at the edge until then.
          !room.direct &&
            "touch:pr-9 group-focus-within:pr-9 group-hover:pr-9 in-[.group:has([data-state=open])]:pr-9",
        )}
      >
        <RoomIcon room={room} className="text-muted-foreground size-4 max-md:size-5" />
        <span className="min-w-0 flex-1 truncate">{room.name}</span>
        {room.muted && !room.is_global && (
          <BellOff
            className="text-muted-foreground size-3.5 shrink-0"
            aria-label={t("mutedHere")}
          />
        )}
        <RowNews room={room} current={current} />
      </button>
      {/* Two people's conversation has nobody to add and nothing to set. */}
      {!room.direct && (
        <DropdownMenu open={menu} onOpenChange={setMenu}>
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
            <DropdownMenuItem onSelect={() => mute.mutate({ roomId: room.id, muted: !room.muted })}>
              {room.muted ? <Bell aria-hidden /> : <BellOff aria-hidden />}
              {t(room.muted ? "unmute" : "mute")}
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
