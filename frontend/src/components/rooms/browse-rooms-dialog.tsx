"use client";

import { useTranslations } from "next-intl";
import { Hash } from "lucide-react";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui";
import { useRoomActions } from "@/hooks/use-rooms";
import { DIALOG_FORM, DIALOG_SCROLL } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import type { Room } from "@/types/room";

/**
 * The open rooms the reader is not in, to join. What one says is read only after
 * joining, so a row shows what the room is for and how many are in it - and the
 * button joins and opens it in one step.
 */
export function BrowseRoomsDialog({
  open,
  onOpenChange,
  rooms,
  onJoined,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  rooms: Room[];
  onJoined: (roomId: string) => void;
}) {
  const t = useTranslations("rooms");
  const { join } = useRoomActions();

  async function enter(room: Room) {
    await join.mutateAsync(room.id);
    onOpenChange(false);
    onJoined(room.id);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={cn(DIALOG_SCROLL, DIALOG_FORM)}>
        <DialogHeader>
          <DialogTitle>{t("browse")}</DialogTitle>
          <DialogDescription>{t("browseHint")}</DialogDescription>
        </DialogHeader>
        {rooms.length === 0 ? (
          <p className="text-muted-foreground py-6 text-center text-sm">{t("noneToJoin")}</p>
        ) : (
          <ul className="divide-border divide-y">
            {rooms.map((room) => (
              <li key={room.id} className="flex items-center gap-3 py-2.5">
                <Hash className="text-muted-foreground size-4 shrink-0" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium">{room.name}</p>
                  {room.description && (
                    <p className="text-muted-foreground line-clamp-2 text-xs">{room.description}</p>
                  )}
                  <p className="text-muted-foreground text-xs">
                    {t("memberCount", { count: room.member_count })}
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  aria-label={t("joinRoom", { name: room.name })}
                  disabled={join.isPending}
                  onClick={() => void enter(room).catch(() => undefined)}
                >
                  {t("join")}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  );
}
