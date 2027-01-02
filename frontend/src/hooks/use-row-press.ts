"use client";

import { useRef, type MouseEvent, type TouchEvent } from "react";

import { useMessageTouch } from "@/hooks/use-message-touch";

/**
 * Hold a list row to open the menu behind its button. Spread the result on the row.
 *
 * The row itself is a button, and lifting the finger clicks it: that one click is
 * dropped, or the conversation would open under its menu.
 */
export function useRowPress(openMenu: () => void) {
  const held = useRef(false);
  const { handlers } = useMessageTouch({
    overControls: true,
    onLongPress: () => {
      held.current = true;
      openMenu();
    },
  });
  return {
    ...handlers,
    onTouchStart: (event: TouchEvent<HTMLElement>) => {
      held.current = false;
      // React hands the row what happens in its menu too, which is drawn elsewhere.
      if (event.currentTarget.contains(event.target as Node)) handlers.onTouchStart(event);
    },
    onClickCapture: (event: MouseEvent) => {
      if (!held.current) return;
      held.current = false;
      event.preventDefault();
      event.stopPropagation();
    },
  };
}
