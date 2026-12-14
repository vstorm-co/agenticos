"use client";

import { useRef, useState } from "react";

import { OPTION_TONES } from "@/lib/table-option-colors";
import { cn } from "@/lib/utils";

import type { Placed } from "./timeline-layout";

/** What a drag or a key changes: the whole bar, or one of its ends. */
export type BarEdit = "move" | "start" | "end";

/** A pointer that travels less than this is a click, not a drag. */
const CLICK_SLOP = 3;

/** About how wide a character of the bar's text is, to tell whether a title fits inside. */
const CHAR_PX = 6.5;
/** The bar's own padding either side of its title. */
const BAR_PADDING = 20;

/**
 * One record on a timeline: a bar from its start to its end, or a diamond at its
 * end. Dragging the bar moves it, dragging an edge moves that date, and the arrow
 * keys move a focused bar by one unit of the scale (with Shift, its end). Nothing
 * is written until the pointer is let go.
 */
export function TimelineBar({
  placed,
  dayWidth,
  unit,
  canEdit,
  label,
  onEdit,
  onOpen,
}: {
  placed: Placed;
  dayWidth: number;
  unit: number;
  canEdit: boolean;
  /** The bar's accessible name: its title and dates. */
  label: string;
  onEdit: (placed: Placed, edit: BarEdit, days: number) => void;
  onOpen: (placed: Placed) => void;
}) {
  const [drag, setDrag] = useState<{ edit: BarEdit; x: number; dx: number } | null>(null);
  const dragged = useRef(false);
  const days = drag ? Math.round(drag.dx / dayWidth) : 0;
  const marker = placed.startDay === null;
  const left = placed.left + (drag && drag.edit !== "end" ? days * dayWidth : 0);
  const width = marker
    ? 0
    : Math.max(
        dayWidth,
        placed.width +
          (drag?.edit === "start" ? -days * dayWidth : drag?.edit === "end" ? days * dayWidth : 0),
      );
  // The tints are soft fills for chips; a bar outlines itself in its colour as well,
  // so one too short to hold its title still reads as a bar on a dark page.
  const tone = placed.tone
    ? cn(OPTION_TONES[placed.tone], "border border-current/35")
    : "bg-foreground/10 text-foreground border border-foreground/15";
  const title = placed.item.title;
  // A title too long for its bar is written after it, whole, as a timeline app
  // does, rather than cut to a letter inside it.
  const inside = !marker && width >= title.length * CHAR_PX + BAR_PADDING;
  const after = [inside ? "" : title, placed.progress !== null ? `${placed.progress}%` : ""]
    .filter(Boolean)
    .join(" · ");

  const handlers = {
    onPointerDown: (event: React.PointerEvent<HTMLButtonElement>) => {
      if (!canEdit || event.button !== 0) return;
      const edge = (event.target as HTMLElement).dataset.edge as BarEdit | undefined;
      event.currentTarget.setPointerCapture?.(event.pointerId);
      dragged.current = false;
      setDrag({ edit: marker ? "move" : (edge ?? "move"), x: event.clientX, dx: 0 });
    },
    onPointerMove: (event: React.PointerEvent<HTMLButtonElement>) => {
      if (!drag) return;
      const dx = event.clientX - drag.x;
      if (Math.abs(dx) >= CLICK_SLOP) dragged.current = true;
      setDrag({ ...drag, dx });
    },
    onPointerUp: () => {
      if (!drag) return;
      setDrag(null);
      // Only a drag writes: a click's jitter on a scale of 3px a day rounds to a
      // day, and the click then opens the record over a change nobody made.
      if (dragged.current && days !== 0) onEdit(placed, drag.edit, days);
    },
    onClick: () => {
      if (dragged.current) {
        dragged.current = false;
        return;
      }
      onOpen(placed);
    },
    onKeyDown: (event: React.KeyboardEvent<HTMLButtonElement>) => {
      if (!canEdit || (event.key !== "ArrowLeft" && event.key !== "ArrowRight")) return;
      event.preventDefault();
      const step = event.key === "ArrowLeft" ? -unit : unit;
      onEdit(placed, event.shiftKey && !marker ? "end" : "move", step);
    },
  };

  if (marker)
    return (
      <>
        <button
          type="button"
          aria-label={label}
          data-timeline-marker={placed.item.record.id}
          className={cn(
            "absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rotate-45 rounded-[2px]",
            "focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none",
            placed.tone ? OPTION_TONES[placed.tone] : "bg-foreground",
            canEdit && "cursor-grab touch-none",
          )}
          style={{ left }}
          {...handlers}
        />
        {after && (
          <span
            aria-hidden
            className="text-foreground pointer-events-none absolute top-1/2 -translate-y-1/2 text-xs whitespace-nowrap"
            style={{ left: left + 12 }}
          >
            {after}
          </span>
        )}
      </>
    );
  return (
    <>
      <button
        type="button"
        aria-label={label}
        data-timeline-bar={placed.item.record.id}
        className={cn(
          "absolute top-1.5 bottom-1.5 overflow-hidden rounded-md px-2.5 text-left text-xs font-medium",
          "focus-visible:ring-ring focus-visible:ring-2 focus-visible:outline-none",
          tone,
          canEdit && "cursor-grab touch-none",
          drag && "shadow-md",
        )}
        style={{ left, width }}
        {...handlers}
      >
        {placed.progress !== null && (
          <span
            aria-hidden
            className="bg-foreground/15 absolute inset-y-0 left-0"
            style={{ width: `${placed.progress}%` }}
          />
        )}
        {inside && <span className="relative block truncate leading-7">{title}</span>}
        {canEdit && (
          <>
            <span
              data-edge="start"
              aria-hidden
              className="absolute inset-y-0 left-0 w-1.5 cursor-ew-resize"
            />
            <span
              data-edge="end"
              aria-hidden
              className="absolute inset-y-0 right-0 w-1.5 cursor-ew-resize"
            />
          </>
        )}
      </button>
      {after && (
        <span
          aria-hidden={!inside ? true : undefined}
          className={cn(
            "pointer-events-none absolute top-1/2 -translate-y-1/2 text-xs whitespace-nowrap tabular-nums",
            inside ? "text-muted-foreground" : "text-foreground",
          )}
          style={{ left: left + width + 6 }}
        >
          {after}
        </span>
      )}
    </>
  );
}
