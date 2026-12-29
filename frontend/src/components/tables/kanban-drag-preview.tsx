"use client";

import { useReducedMotion } from "motion/react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";

import { cn } from "@/lib/utils";
import { KANBAN_CARD } from "./kanban-card";
import type { useKanbanDrag } from "./use-kanban-drag";

type Drag = Pick<
  ReturnType<typeof useKanbanDrag<unknown>>,
  "draggingItem" | "position" | "preview" | "previewRef"
>;

/** The card held under the pointer while it is dragged between a board's lanes. */
export function KanbanDragPreview({ drag, children }: { drag: Drag; children: ReactNode }) {
  const reducedMotion = useReducedMotion();
  const { draggingItem, position, preview, previewRef } = drag;
  if (draggingItem === null || position === null || preview === null) return null;
  return createPortal(
    <div
      ref={previewRef}
      data-kanban-drag-preview
      aria-hidden
      inert
      className={cn(
        KANBAN_CARD,
        "ring-foreground/10 pointer-events-none fixed z-[100] shadow-2xl ring-1 will-change-transform",
      )}
      style={{
        left: position.x - preview.offsetX,
        top: position.y - preview.offsetY,
        width: preview.width,
        minHeight: preview.lifted ? undefined : preview.height,
        // The hook moves the card through --drag-x/--drag-y; lifted
        // with a tilt and a little scale, unless motion is reduced.
        transform: reducedMotion
          ? "translate3d(var(--drag-x, 0), var(--drag-y, 0), 0)"
          : "translate3d(var(--drag-x, 0), var(--drag-y, 0), 0) rotate(2deg) scale(1.03)",
      }}
    >
      {children}
    </div>,
    document.body,
  );
}
