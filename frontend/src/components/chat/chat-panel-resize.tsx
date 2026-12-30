"use client";

import { useState } from "react";

import { Separator } from "@/components/ui/separator";

export const CHAT_PANEL_INITIAL_WIDTH = 55;
/** A room's lists are read beside its messages, and need less than a page or a file does. */
export const ROOM_PANEL_INITIAL_WIDTH = 40;
const CHAT_PANEL_LIMITS = { min: 35, max: 65, step: 2 };

/** A handle seen at rest: a short bar in the middle of the boundary it moves. */
export const PANEL_GRIP =
  "before:absolute before:top-1/2 before:left-1/2 before:h-9 before:w-1 before:-translate-x-1/2 before:-translate-y-1/2 before:rounded-full before:bg-foreground/20 before:transition-colors hover:before:bg-foreground/45 focus-visible:before:bg-foreground/45 before:content-['']";

/**
 * A pane's pointer-captured boundary, also adjustable with the keyboard.
 *
 * By default the handle is the left edge of a pane on the right and the width a
 * percentage of `getBounds`. With `limits` it is pixels; `edge="right"` is the
 * right edge of a pane on the left.
 */
export function ChatPanelResize({
  label,
  controls,
  width,
  onWidthChange,
  getBounds,
  className,
  limits = null,
  edge = "left",
  onReset = () => onWidthChange(CHAT_PANEL_INITIAL_WIDTH),
}: {
  label: string;
  controls: string;
  width: number;
  onWidthChange: (width: number) => void;
  getBounds: () => DOMRect | undefined;
  className?: string;
  limits?: { min: number; max: number; step: number } | null;
  edge?: "left" | "right";
  onReset?: () => void;
}) {
  const { min, max, step } = limits ?? CHAT_PANEL_LIMITS;
  const bounded = (next: number) => Math.min(max, Math.max(min, next));
  const wider = edge === "left" ? "ArrowLeft" : "ArrowRight";
  const [dragging, setDragging] = useState(false);
  return (
    <>
      <Separator
        decorative={false}
        orientation="vertical"
        tabIndex={0}
        aria-label={label}
        aria-controls={controls}
        aria-valuemin={min}
        aria-valuemax={max}
        aria-valuenow={Math.round(width)}
        className={className}
        onKeyDown={(event) => {
          if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
          event.preventDefault();
          onWidthChange(
            event.key === "Home"
              ? min
              : event.key === "End"
                ? max
                : bounded(width + (event.key === wider ? step : -step)),
          );
        }}
        onPointerDown={(event) => {
          if (event.button !== 0) return;
          event.preventDefault();
          event.currentTarget.setPointerCapture(event.pointerId);
          setDragging(true);
        }}
        onPointerMove={(event) => {
          if (!dragging) return;
          const bounds = getBounds();
          if (!bounds || bounds.width <= 0) return;
          const pixels =
            edge === "left" ? bounds.right - event.clientX : event.clientX - bounds.left;
          onWidthChange(bounded(limits ? pixels : (pixels / bounds.width) * 100));
        }}
        onPointerUp={() => setDragging(false)}
        onPointerCancel={() => setDragging(false)}
        onLostPointerCapture={() => setDragging(false)}
        onDoubleClick={onReset}
      />
      {dragging && (
        <div data-native-browser-blocked className="fixed inset-0 z-40 cursor-col-resize" />
      )}
    </>
  );
}
