"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { ChevronDown, Compass, Plus } from "lucide-react";

import { BrowseRoomsDialog } from "./browse-rooms-dialog";
import { CreateRoomDialog } from "./create-room-dialog";
import { RoomRow } from "./room-row";
import { useRoomDirectory, useRooms } from "@/hooks/use-rooms";
import { usePermissions } from "@/hooks/use-permissions";
import { cn } from "@/lib/utils";
import { useChatBandsStore } from "@/stores/chat-sidebar-store";
import { Perm } from "@/types/permissions";

const ROOMS_BAND = "presence:rooms";

const ICON_BUTTON =
  "text-muted-foreground hover:text-foreground hover:bg-muted/60 touch-hit inline-flex size-7 shrink-0 items-center justify-center rounded-md focus-visible:outline-2";

/**
 * The rooms the reader is in, in the chat column under the agents who work for them.
 *
 * A room is opened like any chat: by its id, through the same conversation view.
 * The rooms anybody may join are behind "Browse rooms" rather than in this list,
 * because a room is read only after joining it (#3902) - listing one here would
 * offer a click that opens nothing. Drawn not at all for a reader with no room,
 * none to join, and no right to open one.
 */
export function RoomsSection({
  currentConversationId,
  onOpenRoom,
}: {
  currentConversationId: string | null;
  onOpenRoom: (roomId: string) => void;
}) {
  const t = useTranslations("rooms");
  const { can } = usePermissions();
  const { rooms, error, isLoading, refetch } = useRooms();
  const common = useTranslations("common");
  const folded = useChatBandsStore((state) => state.folded.includes(ROOMS_BAND));
  const toggle = useChatBandsStore((state) => state.toggle);
  const [creating, setCreating] = useState(false);
  const [browsing, setBrowsing] = useState(false);

  const mine = rooms.filter((room) => room.my_role !== null && !room.is_archived);
  const mayCreate = can(Perm.roomsCreate);
  const [page, setPage] = useState(0);
  const emptyViewer = !mayCreate && !mine.length && !error;
  const directory = useRoomDirectory(page, browsing || (emptyViewer && !isLoading));
  if (emptyViewer && !browsing && !directory.error && !directory.total) return null;

  return (
    <section
      aria-labelledby="rooms-heading"
      data-joined={mine.length > 0}
      className="peer/rooms pb-2"
    >
      <div className="flex items-center gap-0.5" data-tour="chat-rooms">
        <h3 id="rooms-heading" className="min-w-0 flex-1">
          <button
            type="button"
            aria-expanded={!folded}
            onClick={() => toggle(ROOMS_BAND, folded)}
            className="group/band text-muted-foreground hover:text-foreground hover:bg-muted/60 flex min-h-8 w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-left text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-2px]"
          >
            <span>{t("heading")}</span>
            {folded && <span className="text-muted-foreground/70 tabular-nums">{mine.length}</span>}
            <ChevronDown
              className={cn(
                "ml-auto h-3.5 w-3.5 opacity-0 transition-[transform,opacity] group-hover/band:opacity-100 group-focus-visible/band:opacity-100",
                folded && "-rotate-90 opacity-100",
              )}
              aria-hidden
            />
          </button>
        </h3>
        <button
          type="button"
          onClick={() => setBrowsing(true)}
          aria-label={t("browse")}
          title={t("browse")}
          className={ICON_BUTTON}
        >
          <Compass className="size-3.5" aria-hidden />
        </button>
        {mayCreate && (
          <button
            type="button"
            data-tour="chat-room-create"
            onClick={() => setCreating(true)}
            aria-label={t("newRoom")}
            title={t("newRoom")}
            className={ICON_BUTTON}
          >
            <Plus className="size-3.5" aria-hidden />
          </button>
        )}
      </div>
      {error && (
        <button
          type="button"
          className="text-muted-foreground hover:text-foreground px-2 py-1 text-xs"
          onClick={() => void refetch()}
        >
          {common("error")} · {common("retry")}
        </button>
      )}
      <div
        className="sidebar-group-content"
        data-open={!folded || undefined}
        inert={folded}
        aria-hidden={folded || undefined}
      >
        <ul aria-label={t("heading")} className="sidebar-group-links min-h-0 space-y-0.5">
          {mine.map((room) => (
            <RoomRow
              key={room.id}
              room={room}
              current={room.id === currentConversationId}
              onOpen={() => onOpenRoom(room.id)}
            />
          ))}
        </ul>
      </div>
      <BrowseRoomsDialog
        open={browsing}
        onOpenChange={(open) => {
          setBrowsing(open);
          setPage(0);
        }}
        directory={directory}
        page={page}
        onPage={setPage}
        onJoined={onOpenRoom}
      />
      {mayCreate && (
        <CreateRoomDialog
          open={creating}
          onOpenChange={setCreating}
          onCreated={(room) => onOpenRoom(room.id)}
        />
      )}
    </section>
  );
}
