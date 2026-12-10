"use client";

import type { HTMLAttributes, ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Plus } from "lucide-react";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { cn } from "@/lib/utils";

import { CalendarEntry, type CalendarEntryModel } from "./calendar-entry";

/** The height of one bar's lane in a month's week, its gap included. */
export const LANE_PX = 24;

/** What a day needs to draw its entries and react to them. */
export interface DayActions {
  untitled: string;
  onOpen: (entry: CalendarEntryModel) => void;
  dragProps: (entry: CalendarEntryModel) => HTMLAttributes<HTMLDivElement> | undefined;
  laneProps: (day: string) => HTMLAttributes<HTMLDivElement>;
  /** Absent for a caller who may not add records. */
  onCreate?: (day: string) => void;
}

/**
 * One day of the grid: its entries, the first `limit` in place and the rest
 * behind "N more". A click on its empty space starts a record on that day.
 */
export function CalendarDay({
  day,
  heading,
  entries,
  limit,
  muted,
  today,
  actions,
  className,
  overlay,
}: {
  day: string;
  heading: ReactNode;
  entries: CalendarEntryModel[];
  limit: number;
  /**
   * In a month, the week draws the day's entries as bars across its days: the
   * day keeps room for `lanes` of them and offers the `hidden` rest behind
   * "N more", listing all of its entries.
   */
  overlay?: { lanes: number; hidden: number };
  muted?: boolean;
  today?: boolean;
  actions: DayActions;
  className?: string;
}) {
  const t = useTranslations("tables.calendar");
  const shown = overlay ? [] : entries.slice(0, limit);
  const hidden = overlay ? overlay.hidden : entries.length - shown.length;
  const draw = (entry: CalendarEntryModel) => (
    <CalendarEntry
      key={entry.key}
      entry={entry}
      untitled={actions.untitled}
      onOpen={() => actions.onOpen(entry)}
      dragProps={actions.dragProps(entry)}
    />
  );
  return (
    <div
      {...actions.laneProps(day)}
      data-calendar-day={day}
      className={cn(
        "group/day data-[drag-over]:bg-accent/60 relative flex min-h-0 min-w-0 flex-col gap-1 p-1.5",
        muted && "bg-muted/30",
        className,
      )}
    >
      <div className="flex items-center justify-between">
        <span
          className={cn(
            "text-muted-foreground inline-flex size-6 items-center justify-center rounded-full text-xs tabular-nums",
            today && "bg-foreground text-background font-medium",
          )}
        >
          {heading}
        </span>
        {actions.onCreate && (
          <button
            type="button"
            onClick={() => actions.onCreate?.(day)}
            aria-label={t("addOn", { day })}
            className="text-muted-foreground hover:text-foreground touch:opacity-100 rounded p-0.5 opacity-0 group-hover/day:opacity-100 focus-visible:opacity-100"
          >
            <Plus className="size-3.5" aria-hidden />
          </button>
        )}
      </div>
      {overlay && overlay.lanes > 0 && (
        <div aria-hidden style={{ height: overlay.lanes * LANE_PX }} className="shrink-0" />
      )}
      {shown.map(draw)}
      {hidden > 0 && (
        <Popover>
          <PopoverTrigger asChild>
            <button
              type="button"
              className="text-muted-foreground hover:text-foreground self-start px-1.5 text-xs"
            >
              {t("more", { count: hidden })}
            </button>
          </PopoverTrigger>
          <PopoverContent align="start" className="flex w-64 flex-col gap-1 p-2">
            {entries.map(draw)}
          </PopoverContent>
        </Popover>
      )}
    </div>
  );
}
