"use client";

import { useTranslations } from "next-intl";
import { Hash, UsersRound } from "lucide-react";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  PaginationBar,
} from "@/components/ui";
import { useRoomActions, type useRoomDirectory } from "@/hooks/use-rooms";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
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
  directory,
  page,
  onPage,
  onJoined,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  directory: ReturnType<typeof useRoomDirectory>;
  page: number;
  onPage: (page: number) => void;
  onJoined: (roomId: string) => void;
}) {
  const t = useTranslations("rooms");
  const common = useTranslations("common");
  const { rooms, pageSize, total, error, isLoading, refetch } = directory;
  const { join } = useRoomActions();

  async function enter(room: Room) {
    await join.mutateAsync(room.id);
    onOpenChange(false);
    onJoined(room.id);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={cn(DIALOG_COLUMN, DIALOG_FORM)}>
        <DialogHeader>
          <DialogTitle>{t("browse")}</DialogTitle>
          <DialogDescription>{t("browseHint")}</DialogDescription>
        </DialogHeader>
        <div key={page} className={DIALOG_BODY}>
          {error ? (
            <Button size="sm" variant="outline" onClick={() => void refetch()}>
              {common("error")} · {common("retry")}
            </Button>
          ) : isLoading ? (
            <p role="status" className="text-muted-foreground py-6 text-center text-sm">
              {common("loading")}
            </p>
          ) : rooms.length === 0 ? (
            <p className="text-muted-foreground py-6 text-center text-sm">{t("noneToJoin")}</p>
          ) : (
            <ul className="divide-border/70 divide-y">
              {rooms.map((room) => (
                <li key={room.id} className="flex items-center gap-2.5 py-3 sm:gap-3">
                  <span className="bg-control text-muted-foreground hidden size-9 shrink-0 items-center justify-center rounded-xl sm:flex">
                    <Hash className="size-4" aria-hidden />
                  </span>
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                      <h3 className="text-sm font-medium wrap-anywhere">{room.name}</h3>
                      <span className="text-muted-foreground inline-flex items-center gap-1 text-xs tabular-nums">
                        <UsersRound className="size-3 shrink-0" aria-hidden />
                        {t("memberCount", { count: room.member_count })}
                      </span>
                    </div>
                    {room.description && (
                      <p
                        className="text-muted-foreground line-clamp-2 text-[13px] leading-5 wrap-anywhere"
                        title={room.description}
                      >
                        {room.description}
                      </p>
                    )}
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    className="touch:min-h-11 shrink-0 rounded-full"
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
        </div>
        <PaginationBar
          page={page}
          pageSize={pageSize}
          total={total}
          onPage={onPage}
          isLoading={isLoading}
        />
      </DialogContent>
    </Dialog>
  );
}
