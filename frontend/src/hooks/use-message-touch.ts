"use client";

import { useCallback, useEffect, useRef, useState, type TouchEvent } from "react";

import { haptic } from "@/lib/mobile/haptics";

/** How long a finger rests on a message before its reactions and actions open. */
export const LONG_PRESS_MS = 500;
/** How far a message is pulled before letting go replies to it. */
export const SWIPE_THRESHOLD = 56;
/** Past this the message stops following the finger. */
const SWIPE_MAX = 80;
/** Movement under this is a finger settling, not a gesture. */
const SLOP = 10;
/**
 * Where a horizontal drag belongs to the content: a table or a code block
 * scrolls sideways, and a reply would take the gesture from it.
 */
const SCROLLS_SIDEWAYS = "pre, table, .overflow-x-auto, [data-no-swipe]";

type Mode = "pending" | "swipe" | "scroll";

interface MessageTouchInput {
  /** Open the message's reactions and actions; null where there are none. */
  onLongPress: (() => void) | null;
  /** Reply to the message; null where it cannot be replied to. */
  onReply: (() => void) | null;
  /** Which way the message is pulled: right for the others' messages, left for one's own. */
  towards: 1 | -1;
}

/**
 * A phone's two gestures on a chat message, as Messenger has them: pull it
 * sideways to reply, rest a finger on it for reactions and actions.
 *
 * Scrolling wins: a drag that starts more vertical than sideways is the page's,
 * and the message never moves. Touch events only, so a mouse never sees any of it.
 */
export function useMessageTouch({ onLongPress, onReply, towards }: MessageTouchInput) {
  const [pulled, setPulled] = useState(0);
  const start = useRef<{ x: number; y: number; mode: Mode; sideways: boolean } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const armed = useRef(false);

  const stopTimer = () => {
    if (timer.current !== null) clearTimeout(timer.current);
    timer.current = null;
  };
  useEffect(() => stopTimer, []);

  const reset = useCallback(() => {
    stopTimer();
    start.current = null;
    armed.current = false;
    setPulled(0);
  }, []);

  const onTouchStart = useCallback(
    (event: TouchEvent) => {
      // A second finger is a pinch, never a gesture on the message: it also ends
      // the one the first finger began, timer and pull included (#3959 review).
      reset();
      const touch = event.touches.length === 1 ? event.touches[0] : undefined;
      if (touch === undefined) return;
      const target = event.target instanceof Element ? event.target : null;
      start.current = {
        x: touch.clientX,
        y: touch.clientY,
        mode: "pending",
        sideways: target?.closest(SCROLLS_SIDEWAYS) != null,
      };
      if (onLongPress) {
        timer.current = setTimeout(() => {
          timer.current = null;
          start.current = null;
          haptic("threshold");
          onLongPress();
        }, LONG_PRESS_MS);
      }
    },
    [onLongPress, reset],
  );

  const onTouchMove = useCallback(
    (event: TouchEvent) => {
      const began = start.current;
      if (began === null) return;
      // The drawer claims an edge drag in document capture, before this row.
      if (event.touches.length > 1 || document.documentElement.dataset.edgeDrawer === "drag") {
        reset();
        return;
      }
      const touch = event.touches[0] as Touch | undefined;
      if (touch === undefined) return;
      const dx = (touch.clientX - began.x) * towards;
      const dy = touch.clientY - began.y;
      if (began.mode === "pending") {
        if (Math.abs(dx) < SLOP && Math.abs(dy) < SLOP) return;
        stopTimer();
        began.mode =
          onReply && !began.sideways && dx > SLOP && dx > Math.abs(dy) * 1.5 ? "swipe" : "scroll";
      }
      if (began.mode !== "swipe") return;
      const distance = Math.min(Math.max(dx, 0), SWIPE_MAX);
      if (distance >= SWIPE_THRESHOLD && !armed.current) {
        armed.current = true;
        haptic("threshold");
      } else if (distance < SWIPE_THRESHOLD) {
        armed.current = false;
      }
      setPulled(distance);
    },
    [onReply, reset, towards],
  );

  const onTouchEnd = useCallback(
    (event: TouchEvent) => {
      // A finger still down means more than one was: no reply from a pinch.
      const replied =
        event.touches.length === 0 && start.current?.mode === "swipe" && armed.current;
      reset();
      if (replied) onReply?.();
    },
    [onReply, reset],
  );

  return {
    handlers: { onTouchStart, onTouchMove, onTouchEnd, onTouchCancel: reset },
    /** How far the message is pulled, signed the way it moves. */
    offset: pulled * towards,
    /** How close the pull is to replying, 0 to 1. */
    progress: Math.min(pulled / SWIPE_THRESHOLD, 1),
  };
}
