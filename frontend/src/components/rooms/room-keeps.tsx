"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Clock3, Gavel, ListTodo, Pin, type LucideIcon } from "lucide-react";

import { useRoomActivity } from "@/hooks/use-room-activity";
import type { Room } from "@/types/room";
import type { RoomTask } from "@/types/room-activity";

import { RoomKeepsDialog, type KeepsTab } from "./room-keeps-dialog";

export const openTask = (task: RoomTask) => task.status !== "done" && task.status !== "cancelled";

/**
 * What the room keeps: pinned, decided, still to do, waiting to be sent. Counts in
 * the header where it has the width, a quiet line under the name on a phone. Only
 * what there is, but for the tasks in the header, which lead to the room's board.
 */
export function RoomKeeps({ room, inHeader = false }: { room: Room; inHeader?: boolean }) {
  const t = useTranslations("rooms.keeps");
  const activity = useRoomActivity(room.id);
  const [tab, setTab] = useState<KeepsTab | null>(null);
  const kept: { tab: KeepsTab; icon: LucideIcon; count: number }[] = [
    { tab: "pins", icon: Pin, count: activity.pins.length },
    { tab: "decisions", icon: Gavel, count: activity.decisions.length },
    { tab: "tasks", icon: ListTodo, count: activity.tasks.filter(openTask).length },
    { tab: "scheduled", icon: Clock3, count: activity.scheduled.length },
  ];
  // Tasks keep their place in the header, or nobody finds the board before the first one.
  const shown = kept.filter(
    ({ tab: opens, count }) =>
      count > 0 || (inHeader && opens === "tasks" && !room.is_archived && !room.direct),
  );
  return (
    <>
      {shown.length > 0 && (
        <nav
          aria-label={t("heading")}
          data-room-keeps={!inHeader || undefined}
          className={
            inHeader
              ? "flex shrink-0 items-center"
              : "border-border flex shrink-0 scrollbar-none items-center gap-1 overflow-x-auto border-b px-2 py-1"
          }
        >
          {shown.map(({ tab: opens, icon: Icon, count }) => (
            <button
              key={opens}
              type="button"
              onClick={() => setTab(opens)}
              title={t(`count.${opens}`, { count })}
              className="text-muted-foreground hover:bg-control hover:text-foreground focus-visible:ring-ring touch:min-h-11 flex min-h-8 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs transition-colors focus-visible:ring-2 focus-visible:outline-none"
            >
              <Icon className="size-3.5" aria-hidden />
              {inHeader ? (
                <>
                  <span className="sr-only">{t(`count.${opens}`, { count })}</span>
                  {count > 0 && (
                    <span aria-hidden className="tabular-nums">
                      {count}
                    </span>
                  )}
                </>
              ) : (
                t(`count.${opens}`, { count })
              )}
            </button>
          ))}
        </nav>
      )}
      {tab && (
        <RoomKeepsDialog
          room={room}
          activity={activity}
          tab={tab}
          onTab={setTab}
          onClose={() => setTab(null)}
        />
      )}
    </>
  );
}
