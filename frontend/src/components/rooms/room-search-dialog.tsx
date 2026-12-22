"use client";

import { useDeferredValue, useState } from "react";
import { useTranslations } from "next-intl";
import { Search } from "lucide-react";

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  Input,
} from "@/components/ui";
import { useRoomSearch } from "@/hooks/use-room-activity";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import type { Room } from "@/types/room";

import { MessageRefRow } from "./message-ref-row";

/** Find a message or a file in one room, and go to its place in it. */
export function RoomSearchDialog({ room, onClose }: { room: Room; onClose: () => void }) {
  const t = useTranslations("rooms.search");
  const common = useTranslations("common");
  const [typed, setTyped] = useState("");
  const asked = useDeferredValue(typed);
  const { hits, isFetching, isError, hasNextPage, fetchNextPage, isFetchingNextPage, refetch } =
    useRoomSearch(room.id, asked);
  const nothing = asked.trim().length > 1 && !isFetching && !isError && hits.length === 0;
  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent className={cn(DIALOG_COLUMN, DIALOG_FORM)}>
        <DialogHeader>
          <DialogTitle>{t("title", { name: room.name })}</DialogTitle>
          <DialogDescription className="sr-only">{t("hint")}</DialogDescription>
        </DialogHeader>
        <div className="relative">
          <Search
            className="text-muted-foreground pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2"
            aria-hidden
          />
          <Input
            type="search"
            value={typed}
            maxLength={200}
            aria-label={t("hint")}
            placeholder={t("hint")}
            onChange={(event) => setTyped(event.target.value)}
            className="ps-9"
          />
        </div>
        <div className={DIALOG_BODY}>
          <p role="status" className="text-muted-foreground text-center text-sm empty:hidden">
            {nothing ? t("nothing") : null}
          </p>
          {isError && (
            <Button variant="outline" onClick={() => void refetch()}>
              {common("error")} · {common("retry")}
            </Button>
          )}
          <ul className="space-y-0.5">
            {hits.map((hit) => (
              <MessageRefRow
                key={hit.message_id}
                roomId={room.id}
                of={hit}
                text={hit.excerpt || hit.files.join(", ")}
                note={hit.files.join(", ") || undefined}
                onOpen={onClose}
              />
            ))}
          </ul>
          {hasNextPage && (
            <Button
              variant="ghost"
              className="w-full"
              disabled={isFetchingNextPage}
              onClick={() => void fetchNextPage()}
            >
              {t("more")}
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
