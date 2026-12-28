"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { ChevronDown, Compass, ListFilter, Plus, Search } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  Input,
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui";
import { ChatLayoutSettings, type useListLayout } from "@/components/chat/chat-layout-settings";

import { BrowseRoomsDialog } from "./browse-rooms-dialog";
import { CreateRoomDialog } from "./create-room-dialog";
import { DirectSection } from "./direct-section";
import { RoomRow } from "./room-row";
import { useRoomDirectory, useRooms } from "@/hooks/use-rooms";
import { usePermissions } from "@/hooks/use-permissions";
import { cn } from "@/lib/utils";
import { useChatBandsStore } from "@/stores/chat-sidebar-store";
import { Perm } from "@/types/permissions";

const ROOMS_BAND = "presence:rooms";

const ICON_BUTTON =
  "text-muted-foreground hover:text-foreground hover:bg-foreground/5 touch-hit inline-flex size-7 shrink-0 items-center justify-center rounded-md focus-visible:outline-2 max-md:bg-control max-md:text-foreground max-md:size-11 max-md:rounded-full max-md:[&_svg]:size-5";

/**
 * The reader's joined rooms, ordered separately from their chats.
 *
 * A room is opened like any chat: by its id, through the same conversation view.
 * The rooms anybody may join are behind "Browse rooms" rather than in this list,
 * because a room is read only after joining it (#3902) - listing one here would
 * offer a click that opens nothing. Keep the controls visible for empty lists.
 */
export function RoomsSection({
  currentConversationId,
  onOpenRoom,
  preferences,
}: {
  preferences: ReturnType<typeof useListLayout>;
  currentConversationId: string | null;
  onOpenRoom: (roomId: string) => void;
}) {
  const t = useTranslations("rooms");
  const ts = useTranslations("chat.sidebar");
  const [search, setSearch] = useState("");
  const { can } = usePermissions();
  const { rooms, error, isLoading, refetch } = useRooms();
  const common = useTranslations("common");
  const folded = useChatBandsStore((state) => state.folded.includes(ROOMS_BAND));
  const toggle = useChatBandsStore((state) => state.toggle);
  const [creating, setCreating] = useState(false);
  const [browsing, setBrowsing] = useState(false);

  const all = rooms.filter((room) => room.my_role !== null && !room.is_archived);
  const joined = all.filter((room) => !room.direct);
  const direct = all.filter((room) => room.direct);
  const order = preferences.layout.roomOrder ?? "name";
  const visibility = preferences.layout.roomFilter ?? "all";
  const term = search.trim().toLocaleLowerCase();
  const mine = joined.filter(
    (room) =>
      (visibility === "all" || room.visibility === visibility) &&
      room.name.toLocaleLowerCase().includes(term),
  );
  // The full joined list arrives in name order. Keep it as the tie-breaker.
  if (order === "reverse") mine.reverse();
  if (order === "unread")
    mine.sort((a, b) => Number(b.unread_count > 0) - Number(a.unread_count > 0));
  if (order === "mentions") mine.sort((a, b) => Number(b.mentioned) - Number(a.mentioned));
  // Everybody's room keeps its place on top, whatever the order.
  mine.sort((a, b) => Number(b.is_global ?? false) - Number(a.is_global ?? false));
  const mayCreate = can(Perm.roomsCreate);
  const [page, setPage] = useState(0);
  const directory = useRoomDirectory(page);
  const nothingToJoin = !directory.error && directory.total === 0;

  return (
    <section aria-labelledby="rooms-heading" data-joined={joined.length > 0} className="pb-2">
      <div
        className="flex min-h-12 items-center gap-0.5 max-md:mb-2 max-md:gap-2"
        data-tour="chat-rooms"
      >
        <h3 id="rooms-heading" className="min-w-0 flex-1">
          <button
            type="button"
            aria-expanded={!folded}
            onClick={() => toggle(ROOMS_BAND, folded)}
            className="group/band text-muted-foreground hover:text-foreground hover:bg-foreground/5 flex min-h-8 w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-[-2px] max-md:px-0"
          >
            <span className="text-foreground text-sm font-semibold max-md:text-[1.375rem] max-md:font-semibold max-md:tracking-tight">
              {t("heading")}
            </span>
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
        {preferences.onChange && (
          <Popover>
            <PopoverTrigger asChild>
              <button
                type="button"
                className={cn(ICON_BUTTON, "relative")}
                aria-label={ts("filters")}
                title={ts("filters")}
              >
                <ListFilter aria-hidden className="size-4" />
                {preferences.customized && (
                  <span
                    aria-hidden
                    className="bg-foreground absolute top-0.5 right-0.5 size-1.5 rounded-full"
                  />
                )}
              </button>
            </PopoverTrigger>
            <PopoverContent
              aria-label={ts("filters")}
              collisionPadding={12}
              align="start"
              className="w-80 max-w-[calc(100vw-1.5rem)] p-4"
            >
              <ChatLayoutSettings
                rooms
                layout={preferences.layout}
                onChange={preferences.onChange}
                customized={preferences.customized}
              />
            </PopoverContent>
          </Popover>
        )}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              data-tour={mayCreate ? "chat-room-create" : undefined}
              aria-label={t("addRoom")}
              title={t("addRoom")}
              className={ICON_BUTTON}
            >
              <Plus className="size-4" aria-hidden />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent data-phone-actions align="end" className="w-max min-w-44">
            {mayCreate && (
              <DropdownMenuItem onSelect={() => setCreating(true)}>
                <Plus aria-hidden />
                {t("newRoom")}
              </DropdownMenuItem>
            )}
            <DropdownMenuItem disabled={nothingToJoin} onSelect={() => setBrowsing(true)}>
              <Compass aria-hidden />
              {nothingToJoin ? t("noneToJoin") : t("browse")}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      <div className="relative mb-2">
        <Search
          className="text-muted-foreground pointer-events-none absolute start-2.5 top-1/2 size-3.5 -translate-y-1/2 max-md:start-4 max-md:size-4.5"
          aria-hidden
        />
        <Input
          type="search"
          value={search}
          aria-label={t("find")}
          placeholder={t("find")}
          onChange={(event) => setSearch(event.target.value)}
          className="bg-foreground/[0.04] h-9 border-transparent ps-8 text-sm shadow-none max-md:h-11 max-md:rounded-full max-md:ps-11 max-md:text-base"
        />
      </div>
      {!folded && !isLoading && !error && !mine.length && (
        <div className="text-muted-foreground px-2 py-4 text-sm">
          {joined.length > 0 ? ts("noMatches") : nothingToJoin ? t("noneToJoin") : t("browseHint")}
        </div>
      )}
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
      <DirectSection
        rooms={direct}
        term={search}
        currentId={currentConversationId}
        onOpen={onOpenRoom}
      />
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
