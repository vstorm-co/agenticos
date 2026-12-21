"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { DragEvent, PointerEvent, RefObject } from "react";

import { haptic } from "@/lib/mobile/haptics";

type DragPreview = {
  width: number;
  height: number;
  offsetX: number;
  offsetY: number;
  lifted?: boolean;
};

/** The grip is on the left. Keep a lifted touch preview inside both edges. */
function previewX(x: number, width?: number): number {
  if (width === undefined) return x;
  const inset = width / 2 + 10;
  return Math.max(inset, Math.min(window.innerWidth - inset, x));
}

/** How close to a board's edge a held card scrolls it, and its fastest step per frame. */
const EDGE = 72;
const MAX_STEP = 22;

/** The board's scroll step for a pointer at `x`: faster the nearer the edge. */
function edgeStep(rect: DOMRect, x: number): number {
  if (x > rect.right - EDGE) return Math.ceil(((x - (rect.right - EDGE)) / EDGE) * MAX_STEP);
  if (x < rect.left + EDGE) return -Math.ceil(((rect.left + EDGE - x) / EDGE) * MAX_STEP);
  return 0;
}

/** Where a held card started and is now, the board it scrolls, and its pending frame. */
interface Follow {
  start: { x: number; y: number };
  at: { x: number; y: number };
  board: HTMLElement | null;
  frame: number | null;
  liftedWidth?: number;
  lastFrame?: number;
  refreshLane: (x: number, y: number) => void;
}

/**
 * One frame of a drag: the preview moved to the pointer, and the board
 * scrolled a step while the card is held near its edge - again next frame
 * until it moves away.
 */
function followFrame(current: Follow, preview: RefObject<HTMLDivElement | null>, now: number) {
  current.frame = null;
  const element = preview.current;
  if (element) {
    element.style.setProperty(
      "--drag-x",
      `${previewX(current.at.x, current.liftedWidth) - current.start.x}px`,
    );
    element.style.setProperty("--drag-y", `${current.at.y - current.start.y}px`);
  }
  const step = current.board ? edgeStep(current.board.getBoundingClientRect(), current.at.x) : 0;
  if (step !== 0 && current.board) {
    // Limit phone movement by elapsed time, including on 120 Hz displays.
    const ms = current.lastFrame === undefined ? 16 : Math.min(32, now - current.lastFrame);
    current.lastFrame = now;
    const before = current.board.scrollLeft;
    current.board.scrollLeft += current.liftedWidth
      ? Math.max(-1, Math.min(1, step / MAX_STEP)) * ms * 0.48
      : step;
    if (current.board.scrollLeft !== before) {
      // The next lane can move under a stationary finger without a pointermove.
      current.refreshLane(current.at.x, current.at.y);
      current.frame = requestAnimationFrame((time) => followFrame(current, preview, time));
    }
  } else {
    current.lastFrame = undefined;
  }
}

/**
 * Pointer capture keeps a card under the cursor; native events remain a fallback.
 * A move starts after six pixels so clicking a card still opens it.
 *
 * React renders the drag once, when it starts. The preview then follows the
 * pointer through two CSS variables written on its element in an animation
 * frame, so a move repaints one card instead of re-rendering the board, and
 * a card held at the board's edge keeps scrolling it until it moves away.
 */
export function useKanbanDrag<T>(onDrop: (item: T, targetOptionId: string | null) => void) {
  const [draggingItem, setDraggingItem] = useState<T | null>(null);
  const [position, setPosition] = useState<{ x: number; y: number } | null>(null);
  const [preview, setPreview] = useState<DragPreview | null>(null);
  const [overLane, setOverLane] = useState<string | null>(null);
  const pointer = useRef<{
    id: number;
    item: T;
    x: number;
    y: number;
    active: boolean;
    preview: DragPreview;
  } | null>(null);
  const suppressClick = useRef(false);
  const previewRef = useRef<HTMLDivElement | null>(null);
  const follow = useRef<Follow | null>(null);
  const lastLane = useRef<string | null>(null);
  const stopFollowing = useCallback(() => {
    const current = follow.current;
    if (current?.frame != null) cancelAnimationFrame(current.frame);
    follow.current = null;
  }, []);
  useEffect(() => stopFollowing, [stopFollowing]);
  const reset = useCallback(() => {
    stopFollowing();
    lastLane.current = null;
    pointer.current = null;
    setDraggingItem(null);
    setPosition(null);
    setPreview(null);
    setOverLane(null);
  }, [stopFollowing]);
  useEffect(() => {
    if (draggingItem === null) return;
    const cancel = (event: KeyboardEvent) => {
      if (event.key === "Escape") reset();
    };
    document.addEventListener("keydown", cancel);
    return () => document.removeEventListener("keydown", cancel);
  }, [draggingItem, reset]);
  // The lane under the pointer, looking through what is drawn over it: a
  // month calendar's bars sit in an overlay above the days, not inside them,
  // so the topmost element alone would drop a record released on a bar.
  const hitLane = (x: number, y: number) => {
    const top = document.elementFromPoint?.(x, y)?.closest<HTMLElement>("[data-kanban-lane]");
    if (top) return top;
    for (const element of document.elementsFromPoint?.(x, y) ?? []) {
      const lane = element.closest<HTMLElement>("[data-kanban-lane]");
      if (lane) return lane;
    }
    return null;
  };

  function refreshLane(x: number, y: number) {
    const lane = hitLane(x, y);
    const over = lane?.dataset.kanbanAccepts === "true" ? (lane.dataset.kanbanLane ?? null) : null;
    if (over === lastLane.current) return;
    if (over !== null && lastLane.current !== null) haptic("selection");
    lastLane.current = over;
    setOverLane(over);
  }

  function cardProps(item: T) {
    return {
      draggable: false,
      style: { opacity: draggingItem === item ? 0.35 : undefined },
      onPointerDown: (event: PointerEvent<HTMLDivElement>) => {
        if (
          event.button !== 0 ||
          (event.target instanceof Element && event.target.closest("[data-kanban-actions]"))
        )
          return;
        // Keep both axes available for scrolling lanes. Only the handle opts
        // out of native panning before WebKit decides to cancel the pointer.
        const byHandle =
          event.pointerType === "touch" &&
          event.currentTarget.hasAttribute("data-touch-drag-handle");
        if (
          byHandle &&
          !(event.target instanceof Element && event.target.closest("[data-kanban-handle]"))
        )
          return;
        suppressClick.current = false;
        const bounds = event.currentTarget.getBoundingClientRect();
        const width = byHandle ? Math.min(bounds.width, window.innerWidth - 20, 248) : bounds.width;
        pointer.current = {
          id: event.pointerId,
          item,
          x: event.clientX,
          y: event.clientY,
          active: false,
          preview: {
            width,
            height: bounds.height,
            offsetX: byHandle ? width / 2 : event.clientX - bounds.left,
            offsetY: byHandle ? 92 : event.clientY - bounds.top,
            lifted: byHandle || undefined,
          },
        };
      },
      onPointerMove: (event: PointerEvent<HTMLDivElement>) => {
        const current = pointer.current;
        if (current === null || current.id !== event.pointerId) return;
        if (!current.active && Math.hypot(event.clientX - current.x, event.clientY - current.y) < 6)
          return;
        const at = { x: event.clientX, y: event.clientY };
        if (!current.active) {
          event.currentTarget.setPointerCapture?.(event.pointerId);
          setPreview(current.preview);
          setDraggingItem(current.item);
          const liftedWidth = current.preview.lifted ? current.preview.width : undefined;
          const start = { x: previewX(at.x, liftedWidth), y: at.y };
          setPosition(start);
          follow.current = {
            start,
            liftedWidth,
            refreshLane,
            at,
            board: event.currentTarget.closest<HTMLElement>("[data-kanban-board]"),
            frame: null,
          };
        }
        current.active = true;
        suppressClick.current = true;
        event.preventDefault();
        refreshLane(event.clientX, event.clientY);
        const following = follow.current;
        if (following) {
          following.at = at;
          if (following.frame === null) {
            // The first step lands with the move itself, so a card held still
            // at the edge starts scrolling now; the frames carry it on.
            const step = following.board
              ? edgeStep(following.board.getBoundingClientRect(), at.x)
              : 0;
            if (step !== 0 && following.board && !following.liftedWidth)
              following.board.scrollLeft += step;
            following.frame = requestAnimationFrame((time) =>
              followFrame(following, previewRef, time),
            );
          }
        }
      },
      onPointerUp: (event: PointerEvent<HTMLDivElement>) => {
        const current = pointer.current;
        if (current?.id !== event.pointerId) return;
        const lane = hitLane(event.clientX, event.clientY);
        if (current.active && lane?.dataset.kanbanAccepts === "true") {
          haptic("success");
          onDrop(
            current.item,
            lane.dataset.kanbanLane === "__none__" ? null : (lane.dataset.kanbanLane ?? null),
          );
        }
        reset();
      },
      onPointerCancel: reset,
      onClickCapture: (event: React.MouseEvent) => {
        if (suppressClick.current) {
          event.preventDefault();
          event.stopPropagation();
          suppressClick.current = false;
        }
      },
      onDragStart: (event: DragEvent) => {
        if (pointer.current !== null) {
          event.preventDefault();
          return;
        }
        // Firefox starts no drag from an element that is not a link or an image
        // unless the drag carries data. What it carries is never read: the drop
        // reads `draggingItem`.
        event.dataTransfer.setData("text/plain", "");
        event.dataTransfer.effectAllowed = "move";
        setDraggingItem(item);
      },
      onDragEnd: () => setDraggingItem(null),
    };
  }

  /** `accepts=false` for the read-only archived catch-all lane: a drop there is refused before it fires. */
  function laneProps(targetOptionId: string | null, accepts: boolean) {
    return {
      "data-kanban-lane": targetOptionId ?? "__none__",
      "data-kanban-accepts": String(accepts),
      "data-drag-over": overLane === (targetOptionId ?? "__none__") || undefined,
      onDragOver: (event: DragEvent) => {
        if (accepts) event.preventDefault();
      },
      onDrop: (event: DragEvent) => {
        event.preventDefault();
        if (accepts && draggingItem !== null) onDrop(draggingItem, targetOptionId);
        setDraggingItem(null);
      },
    };
  }

  return { draggingItem, position, preview, previewRef, cardProps, laneProps };
}
