"use client";

import { useEffect } from "react";

const FIELDS = "input, textarea, [contenteditable]:not([contenteditable='false'])";
const CONTENT = "a[href], img, video, audio, canvas, iframe, object";
const CHROME = "aside, nav, [role='tablist'], [data-titlebar]";

/** Whether the browser's own menu has something to offer where it was asked for. */
export function offersBrowserMenu(target: EventTarget | null, selected: boolean): boolean {
  if (!(target instanceof Element)) return false;
  if (target.closest(FIELDS)) return true;
  if (target.closest(CHROME)) return false;
  return selected || target.closest(CONTENT) !== null;
}

/**
 * Keeps the browser's menu - Reload, Back - off the app's own surfaces.
 *
 * A right click on a toolbar or on empty space answers nothing in an application.
 * Fields, links, pictures and selected text keep the menu, and a menu of the
 * console's own has already taken the event by the time it gets here.
 */
export function useAppContextMenu(enabled: boolean): void {
  useEffect(() => {
    if (!enabled) return;
    const quiet = (event: MouseEvent) => {
      const selected = !(window.getSelection()?.isCollapsed ?? true);
      if (!event.defaultPrevented && !offersBrowserMenu(event.target, selected))
        event.preventDefault();
    };
    window.addEventListener("contextmenu", quiet);
    return () => window.removeEventListener("contextmenu", quiet);
  }, [enabled]);
}
