"use client";

import type { HTMLAttributes, ReactNode } from "react";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { OPTION_TONES } from "@/lib/table-option-colors";
import { cn } from "@/lib/utils";
import type { OptionColor } from "@/types/tables";

/** One thing on a calendar day: a record of this table, or a read-only entry of a layer. */
export interface CalendarEntryModel {
  key: string;
  title: string;
  time: string;
  color: OptionColor | null;
  /** `record` is this table's and may be dragged; the rest are layers, read-only. */
  source: "record" | "layer" | "run";
  /** The day shown is not the entry's first, so it reads as a continuation. */
  continued?: boolean;
  /** It goes on past the last day drawn: its right end is square. */
  continues?: boolean;
  /** An agent's face, for a run. */
  leading?: ReactNode;
  /** Opened in place instead of `onOpen`: an agent run's card. */
  popover?: ReactNode;
}

export function CalendarEntry({
  entry,
  untitled,
  onOpen,
  dragProps,
  roomy = false,
}: {
  entry: CalendarEntryModel;
  untitled: string;
  onOpen: () => void;
  dragProps?: HTMLAttributes<HTMLDivElement>;
  /** A day on its own: a full row with the time in a column, not a chip in a cell. */
  roomy?: boolean;
}) {
  const tone = entry.source === "record" && entry.color ? OPTION_TONES[entry.color] : "bg-muted/60";
  const button = (
    <button
      type="button"
      onClick={entry.popover ? undefined : onOpen}
      className="focus-visible:after:outline-ring min-w-0 flex-1 truncate text-left outline-none after:absolute after:inset-0 after:rounded-md focus-visible:after:outline-2"
    >
      {roomy ? (
        <span className="flex items-baseline gap-3">
          <span className="text-muted-foreground w-12 shrink-0 tabular-nums">{entry.time}</span>
          <span className="truncate">{entry.title || untitled}</span>
        </span>
      ) : (
        <>
          {entry.time && <span className="mr-1 tabular-nums opacity-70">{entry.time}</span>}
          {entry.title || untitled}
        </>
      )}
    </button>
  );
  return (
    <div
      {...dragProps}
      data-calendar-entry={entry.key}
      className={cn(
        "relative flex min-w-0 items-center gap-1.5",
        roomy ? "rounded-lg px-3 py-2 text-sm" : "rounded-md px-1.5 py-0.5 text-xs",
        tone,
        entry.source !== "record" && "text-muted-foreground border-border border border-dashed",
        entry.continued && "rounded-l-none",
        entry.continues && "rounded-r-none",
      )}
      style={{ ...dragProps?.style, touchAction: dragProps ? "pan-y" : undefined }}
    >
      {entry.leading}
      {entry.popover ? (
        <Popover>
          <PopoverTrigger asChild>{button}</PopoverTrigger>
          <PopoverContent align="start" className="w-auto">
            {entry.popover}
          </PopoverContent>
        </Popover>
      ) : (
        button
      )}
    </div>
  );
}
