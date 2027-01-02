"use client";

import { useCallback, useEffect, useRef, type TouchEvent } from "react";

import { haptic } from "@/lib/mobile/haptics";

/** How long a finger rests on a message before its reactions and actions open. */
export const LONG_PRESS_MS = 420;
/** Allow a finger to settle without treating a scroll as a press. */
const SLOP = 10;

interface MessageTouchInput {
  onLongPress: (() => void) | null;
  /** The whole row can be held, buttons and links in it included - all but its menu's own. */
  overControls?: boolean;
}

const CONTROLS =
  "a, button, input, textarea, select, summary, [role='button'], [contenteditable='true'], [data-message-text]";
const OWN_MENU = "[aria-haspopup], input, textarea, select";

function selectionOrDrawerActive() {
  return (
    document.getSelection()?.isCollapsed === false ||
    document.documentElement.dataset.edgeDrawer === "drag"
  );
}

/** Hold the space around a message for actions. Its text belongs to native selection. */
export function useMessageTouch({ onLongPress, overControls = false }: MessageTouchInput) {
  const press = useRef<{
    row: HTMLElement;
    x: number;
    y: number;
    timer: ReturnType<typeof setTimeout>;
  } | null>(null);

  const reset = useCallback(() => {
    if (!press.current) return;
    clearTimeout(press.current.timer);
    delete press.current.row.dataset.gesture;
    press.current = null;
  }, []);
  useEffect(() => reset, [reset]);

  const onTouchStart = useCallback(
    (event: TouchEvent<HTMLElement>) => {
      reset();
      const touch = event.touches.length === 1 ? event.touches[0] : undefined;
      if (!onLongPress || !touch || selectionOrDrawerActive()) return;
      if (
        event.target instanceof Element &&
        event.target.closest(overControls ? OWN_MENU : CONTROLS)
      )
        return;

      const row = event.currentTarget;
      row.dataset.gesture = "press";
      press.current = {
        row,
        x: touch.clientX,
        y: touch.clientY,
        timer: setTimeout(() => {
          reset();
          if (selectionOrDrawerActive()) return;
          haptic("threshold");
          onLongPress();
        }, LONG_PRESS_MS),
      };
    },
    [onLongPress, overControls, reset],
  );

  const onTouchMove = useCallback(
    (event: TouchEvent) => {
      const start = press.current;
      if (!start) return;
      const touch = event.touches.length === 1 ? event.touches[0] : undefined;
      if (
        !touch ||
        Math.hypot(touch.clientX - start.x, touch.clientY - start.y) >= SLOP ||
        selectionOrDrawerActive()
      ) {
        reset();
      }
    },
    [reset],
  );

  return { handlers: { onTouchStart, onTouchMove, onTouchEnd: reset, onTouchCancel: reset } };
}
