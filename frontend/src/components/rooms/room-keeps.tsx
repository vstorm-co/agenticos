"use client";

import { Clock3, Gavel, ListTodo, PanelRight, Pin } from "lucide-react";
import { useTranslations } from "next-intl";

import { PanelRow, PanelRows } from "@/components/chat/chat-panel-parts";
import {
  isRoomPanel,
  ROOM_PANELS,
  useRequiredChatWorkspace,
} from "@/components/chat/chat-workspace-context";
import { useRoomActivity } from "@/hooks/use-room-activity";
import { cn } from "@/lib/utils";
import type { Room } from "@/types/room";

import { taskOver } from "./room-task-row";

const ROOM_ICONS = { tasks: ListTodo, decisions: Gavel, pins: Pin, scheduled: Clock3 };

/** How much the room keeps, said in a line: "1 decision · 2 tasks". */
function useKept(room: Room) {
  const t = useTranslations("rooms.keeps.count");
  const { pins, decisions, tasks, scheduled } = useRoomActivity(room.id);
  const kept = (
    [
      ["tasks", tasks.filter((task) => !taskOver(task)).length],
      ["decisions", decisions.length],
      ["pins", pins.length],
      ["scheduled", scheduled.length],
    ] as const
  ).filter(([, count]) => count > 0);
  return {
    kept,
    first: kept[0]?.[0],
    total: kept.reduce((sum, [, count]) => sum + count, 0),
    said: kept.map(([what, count]) => t(what, { count })).join(" · "),
  };
}

/**
 * The one way from a room's header to all that lives beside its messages: its
 * tasks, decisions, pins and files, listed in the panel it opens and closes.
 */
export function RoomPanelButton({ room }: { room: Room }) {
  const t = useTranslations("rooms.keeps");
  const { activePanel, lastPanel, openPanel, close } = useRequiredChatWorkspace();
  const { total, said } = useKept(room);
  const open = activePanel !== null;
  return (
    <button
      type="button"
      aria-expanded={open}
      aria-label={said ? `${t("panel")}: ${said}` : t("panel")}
      title={said || t("panel")}
      onClick={(event) =>
        open
          ? close()
          : openPanel(isRoomPanel(lastPanel) ? lastPanel : "files", event.currentTarget)
      }
      className={cn(
        "text-muted-foreground hover:bg-control hover:text-foreground focus-visible:ring-ring flex h-9 min-w-9 shrink-0 items-center justify-center gap-2 rounded-lg px-3 text-xs transition-colors focus-visible:ring-2 focus-visible:outline-none",
        open && "bg-control text-foreground",
      )}
    >
      <PanelRight className="size-4 shrink-0" aria-hidden />
      {total > 0 && (
        <span aria-hidden className="tabular-nums">
          {total}
        </span>
      )}
    </button>
  );
}

/** What the room keeps, a row each, at the top of its panel. */
export function RoomKeepsRows({ room }: { room: Room }) {
  const t = useTranslations("rooms.keeps");
  const { openPanel } = useRequiredChatWorkspace();
  const counts = new Map<string, number>(useKept(room).kept);
  return (
    <PanelRows>
      {ROOM_PANELS.map((panel) => {
        const Icon = ROOM_ICONS[panel];
        const count = counts.get(panel);
        return (
          <PanelRow
            key={panel}
            mark={<Icon aria-hidden />}
            name={t(`tab.${panel}`)}
            count={count}
            onOpen={() => openPanel(panel)}
          />
        );
      })}
    </PanelRows>
  );
}

/** On a phone, a quiet line under the room's name; nothing where the room keeps nothing. */
export function RoomKeepsLine({ room }: { room: Room }) {
  const { openPanel } = useRequiredChatWorkspace();
  const { first, said } = useKept(room);
  if (!first) return null;
  return (
    <div data-room-keeps className="border-border flex shrink-0 border-b px-2 py-1">
      <button
        type="button"
        onClick={(event) => openPanel(first, event.currentTarget)}
        className="text-muted-foreground active:bg-control focus-visible:ring-ring flex min-h-11 min-w-0 items-center gap-2 rounded-lg px-3 text-xs focus-visible:ring-2 focus-visible:outline-none"
      >
        <ListTodo className="size-4 shrink-0" aria-hidden />
        <span className="truncate">{said}</span>
      </button>
    </div>
  );
}
